// simple-phone additions to the PJSUA2 binding. scripts/build_pjsip.sh
// appends this file to pjsua2.i before it runs SWIG.

%inline %{
// Header names in compact form (i:, f:, t:, v:...) in every message PJSIP
// sends. pjsip_cfg() is process-wide: it applies to every account.
void setCompactForm(bool enabled)
{
    pjsip_cfg()->endpt.use_compact_form = enabled ? PJ_TRUE : PJ_FALSE;
}

bool getCompactForm()
{
    return pjsip_cfg()->endpt.use_compact_form == PJ_TRUE;
}
%}

%inline %{
// SendRequestParam.userData pairs a request with its onSendRequest. SWIG
// reads a Token (void *) back as an int but cannot set one from Python.
void setRequestToken(pj::SendRequestParam &prm, long long token)
{
    prm.userData = (pj::Token)(intptr_t)token;
}
%}

%inline %{
// RTP SSRC of an audio stream (OnStreamCreatedParam.stream): ours, or with
// peer the one in the far end's RTP. -1 when there is none yet.
long long streamSsrc(long long stream, bool peer)
{
    pjmedia_stream_rtp_sess_info info;
    if (!stream || pjmedia_stream_get_rtp_session_info(
            (pjmedia_stream *)(intptr_t)stream, &info) != PJ_SUCCESS)
        return -1;
    if (peer)
        return info.rx_rtp->has_peer_ssrc ? (long long)info.rx_rtp->peer_ssrc : -1;
    return (long long)pj_ntohl(info.tx_rtp->out_hdr.ssrc);
}
%}

%inline %{
// SIP transaction timers (RFC 3261 T1, T2, T4) and the transaction timeout
// (timer B/F/D), in ms. Process-wide in PJSIP, like setCompactForm.
void setSipTimers(unsigned t1, unsigned t2, unsigned t4, unsigned timeout)
{
    pjsip_tsx_set_timers(t1, t2, t4, timeout);
}
%}

%inline %{
// RTCP-XR VoIP metrics (RFC 3611) of an audio stream: what we measured
// (rx, sent to the far end) or, with peer, what the far end reported about
// our audio. Empty when XR is off or no report exists yet. The order is the
// one of XR_FIELDS in simple_phone/core/metrics.py.
pj::IntVector streamXr(long long stream, bool peer)
{
    pj::IntVector out;
#if defined(PJMEDIA_HAS_RTCP_XR) && PJMEDIA_HAS_RTCP_XR != 0
    pjmedia_rtcp_xr_stat stat;
    if (!stream || pjmedia_stream_get_stat_xr(
            (pjmedia_stream *)(intptr_t)stream, &stat) != PJ_SUCCESS)
        return out;
    const pjmedia_rtcp_xr_stream_stat &dir = peer ? stat.tx : stat.rx;
    if (dir.voip_mtc.update.sec == 0 && dir.voip_mtc.update.msec == 0)
        return out;
    const int values[] = {
        dir.voip_mtc.loss_rate, dir.voip_mtc.discard_rate,
        dir.voip_mtc.burst_den, dir.voip_mtc.gap_den,
        dir.voip_mtc.burst_dur, dir.voip_mtc.gap_dur,
        dir.voip_mtc.rnd_trip_delay, dir.voip_mtc.end_sys_delay,
        dir.voip_mtc.signal_lvl, dir.voip_mtc.noise_lvl, dir.voip_mtc.rerl,
        dir.voip_mtc.r_factor, dir.voip_mtc.mos_lq, dir.voip_mtc.mos_cq,
        dir.voip_mtc.jb_nom, dir.voip_mtc.jb_max, dir.voip_mtc.jb_abs_max,
    };
    out.assign(values, values + sizeof(values) / sizeof(values[0]));
#endif
    return out;
}
%}

%{
#include <pjsua-lib/pjsua_internal.h>

static pj_bool_t simple_phone_user_is(const pjsua_acc *acc, const pjsip_uri *uri)
{
    const pjsip_sip_uri *sip;
    if (!uri || !(PJSIP_URI_SCHEME_IS_SIP(uri) || PJSIP_URI_SCHEME_IS_SIPS(uri)))
        return PJ_FALSE;
    sip = (const pjsip_sip_uri *)pjsip_uri_get_uri((pjsip_uri *)uri);
    return pj_stricmp(&acc->user_part, &sip->user) == 0;
}

static void simple_phone_find_acc(const pjsip_rx_data *rdata, pjsua_acc_id *acc_id)
{
    pjsip_transport *tp = rdata->tp_info.transport;
    unsigned i;
    if (pjsua_acc_is_valid(*acc_id)) {
        const pjsua_acc *acc = &pjsua_var.acc[*acc_id];
        if ((rdata->msg_info.to && simple_phone_user_is(acc, rdata->msg_info.to->uri)) ||
            (rdata->msg_info.msg->type == PJSIP_REQUEST_MSG &&
             simple_phone_user_is(acc, rdata->msg_info.msg->line.req.uri)))
            return;  /* PJSUA matched the account's user: keep it */
    }
    for (i = 0; i < pjsua_var.acc_cnt; ++i) {
        pjsua_acc_id id = pjsua_var.acc_ids[i];
        pjsua_transport_id t = pjsua_var.acc[id].cfg.transport_id;
        void *owned;
        if (!pjsua_var.acc[id].valid || t < 0 || t >= (int)PJ_ARRAY_SIZE(pjsua_var.tpdata))
            continue;
        owned = pjsua_var.tpdata[t].data.ptr;  /* UDP: the transport; TCP/TLS: its listener */
        if (owned && (owned == (void *)tp || owned == (void *)tp->factory)) {
            *acc_id = id;
            return;
        }
    }
}
%}

%inline %{
// pjsua_call_on_tsx_state_changed answers only these three INFO, and the dialog
// sends 500 to the others. Call it in on_call_tsx_state, which comes first.
// -1: PJSUA answers this one; else the status of sending our 200.
int answerInfo(const pj::SipTransaction &transaction, const pj::SipRxData &data)
{
    pjsip_transaction *tsx = (pjsip_transaction*)transaction.pjTransaction;
    pjsip_rx_data *rdata = (pjsip_rx_data*)data.pjRxData;
    pjsip_msg_body *body = rdata->msg_info.msg->body;
    if (body && body->len &&
        pj_stricmp2(&body->content_type.type, "application") == 0) {
        const pj_str_t *subtype = &body->content_type.subtype;
        if (pj_stricmp2(subtype, "media_control+xml") == 0 ||
            pj_stricmp2(subtype, "dtmf-relay") == 0 ||
            pj_stricmp2(subtype, "trickle-ice-sdpfrag") == 0)
            return -1;
    }
    pjsip_tx_data *tdata;
    pj_status_t status =
        pjsip_endpt_create_response(tsx->endpt, rdata, 200, NULL, &tdata);
    if (status == PJ_SUCCESS)
        status = pjsip_tsx_send_msg(tsx, tdata);
    return status;
}
%}
%inline %{
// A request whose To/Request-URI user matches no account (e.g. a DID the PBX
// put there) goes to the account that owns the transport, i.e. the SIP port,
// it arrived on. PJSUA alone only compares the transport type, so every
// account ties and the first one takes it. Call after libInit.
void routeIncomingByTransport()
{
    pjsua_var.ua_cfg.cb.on_acc_find_for_incoming = &simple_phone_find_acc;
}
%}

%{
// Moves the hidden routes (Config.route) of one list to the front of another.
static void moveHidden(pjsip_hdr *from, pjsip_hdr *to)
{
    const pj_str_t HIDE = pj_str((char*)"hide");
    pjsip_hdr *next;
    for (pjsip_hdr *hdr = from->next; hdr != from; hdr = next) {
        next = hdr->next;
        if (hdr->type != PJSIP_H_ROUTE)
            continue;
        pjsip_uri *uri = ((pjsip_route_hdr*)hdr)->name_addr.uri;
        if (!PJSIP_URI_SCHEME_IS_SIP(uri))
            continue;
        pjsip_sip_uri *sip = (pjsip_sip_uri*)pjsip_uri_get_uri(uri);
        if (pjsip_param_find(&sip->other_param, &HIDE)) {
            pj_list_erase(hdr);
            pj_list_push_front(to, hdr);
        }
    }
}
%}

%inline %{
// The routes of an account apply to all it sends, and PJSUA has no option for
// one request: `on` false puts the hidden one aside, true brings it back.
void useRoute(int acc_id, bool on)
{
    static pjsip_hdr aside[PJSUA_MAX_ACC];
    if (!pjsua_acc_is_valid(acc_id))
        return;
    pjsip_hdr *routes = (pjsip_hdr*)&pjsua_var.acc[acc_id].route_set;
    pjsip_hdr *kept = &aside[acc_id];
    if (!kept->next)
        pj_list_init(kept);
    if (on)
        pj_list_merge_first(routes, kept);
    else
        moveHidden(routes, kept);
}

// A call has its own copy of the routes, and PJSIP sends the same INVITE again
// after a 3xx. These two only from onCallRedirected: it has the dialog locked.
void leaveRoute(int call_id)
{
    pjsip_inv_session *inv = pjsua_var.calls[call_id].inv;
    pjsip_hdr dropped;
    pj_list_init(&dropped);
    moveHidden((pjsip_hdr*)&inv->dlg->route_set, &dropped);
    moveHidden((pjsip_hdr*)&inv->invite_req->msg->hdr, &dropped);
}

// Where the 3xx points: OnCallRedirectedParam.targetUri comes without the port.
std::string redirectTarget(int call_id)
{
    char uri[PJSIP_MAX_URL_SIZE];
    int len = pjsip_uri_print(PJSIP_URI_IN_REQ_URI,
        pjsua_var.calls[call_id].inv->dlg->target_set.current->uri,
        uri, sizeof(uri));
    return std::string(uri, len > 0 ? len : 0);
}

// Our tag in the dialog of a call: the two legs of a call share the Call-ID.
std::string localTag(int call_id)
{
    pjsip_inv_session *inv = pjsua_var.calls[call_id].inv;
    if (!inv)
        return std::string();
    const pj_str_t &tag = inv->dlg->local.info->tag;
    return std::string(tag.ptr, tag.slen);
}

// The PUBLISH session of an account, 0 when it has none: PJSUA drops it when
// the server refuses, and says which account in no callback nor log line.
long long publishSession(int acc_id)
{
    return pjsua_acc_is_valid(acc_id)
        ? (long long)(intptr_t)pjsua_var.acc[acc_id].publish_sess : 0;
}

// Take the presence off the server. The session ends with the answer.
void unpublish(int acc_id)
{
    if (publishSession(acc_id) && pjsua_var.acc[acc_id].cfg.publish_enabled)
        pjsua_pres_unpublish(&pjsua_var.acc[acc_id], 0);
}

// Before an account goes: a late answer would clear the session of the next
// account to take its place in pjsua_var. The request already sent goes on.
void endPublish(int acc_id)
{
    if (publishSession(acc_id)) {
        pjsip_publishc_destroy(pjsua_var.acc[acc_id].publish_sess);
        pjsua_var.acc[acc_id].publish_sess = NULL;
    }
}
%}

%inline %{
// What this build of PJSIP was compiled with: phone.capabilities() reports
// it, so an application can tell before it tries (TLS, SRTP, video).
bool buildHasTls() { return PJSIP_HAS_TLS_TRANSPORT != 0; }
bool buildHasSrtp() { return PJMEDIA_HAS_SRTP != 0; }
bool buildHasVideo() { return PJMEDIA_HAS_VIDEO != 0; }
int buildMaxCalls() { return PJSUA_MAX_CALLS; }
int buildMaxAccounts() { return PJSUA_MAX_ACC; }
%}

%{
#include <chrono>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>

// Packets waiting for RtpCapture::take(), written by the media threads.
struct RtpLog {
    std::mutex lock;
    std::string data;
};

// A media transport that hands everything to the one below it (UDP, ICE or
// SRTP) and copies the packets that go through. PJSUA puts SRTP below: the
// copies are not encrypted. Like PJMEDIA's transport_adapter_sample.c.
struct RtpTap : pjmedia_transport {
    enum { RTP, RTCP };
    pjmedia_transport *next;
    bool close_next, counted;  // counted: we hold a reference to grp_lock
    bool mux, rtcp_heard;  // mux: RTCP comes and goes on the RTP port
    bool ice;  // in use: PJMEDIA does not switch addresses then
    int rtcp_moved;  // RTCP packets in a row from another address
    std::shared_ptr<RtpLog> log;  // its lock also guards what follows
    char ours[2][64], theirs[2][64];
    void *user;
    void (*rtp_cb)(void *, void *, pj_ssize_t);
    void (*rtp_cb2)(pjmedia_tp_cb_param *);
    void (*rtcp_cb)(void *, void *, pj_ssize_t);
};

static RtpTap *rtp_tap(pjmedia_transport *tp) { return static_cast<RtpTap *>(tp); }

static void rtp_address(char (&out)[64], const void *address)
{
    out[0] = '\0';
    if (address && pj_sockaddr_has_addr(address))
        pj_sockaddr_print((const pj_sockaddr_t *)address, out, sizeof(out), 3);
}

// One record: microseconds since the epoch, size, sent, RTCP, source and
// target ("host:port", padded with NUL), packet. Read by core/rtp.py.
static void rtp_copy(RtpTap *tap, bool sent, int kind, const void *packet,
                     size_t size, const char *peer)
{
    const pj_int64_t at = std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::system_clock::now().time_since_epoch()).count();
    const pj_uint32_t length = (pj_uint32_t)size;
    const char flags[2] = { (char)sent, (char)(kind == RtpTap::RTCP) };
    std::string &out = tap->log->data;
    out.append((const char *)&at, sizeof(at));
    out.append((const char *)&length, sizeof(length));
    out.append(flags, sizeof(flags));
    out.append(sent ? tap->ours[kind] : peer, 64);
    out.append(sent ? peer : tap->ours[kind], 64);
    out.append((const char *)packet, size);
}

static void rtp_received(pjmedia_tp_cb_param *param)
{
    RtpTap *tap = (RtpTap *)param->user_data;
    char source[64] = "", rtcp_source[64] = "";
    rtp_address(source, param->src_addr);
    if (!param->src_addr) {  // with ICE; only the transport knows it
        pjmedia_transport_info info;
        pjmedia_transport_info_init(&info);
        pjmedia_transport_get_info(tap->next, &info);
        rtp_address(source, &info.src_rtp_name);
    } else {
        pj_sockaddr next;
        pj_sockaddr_cp(&next, param->src_addr);
        pj_sockaddr_set_port(&next, pj_sockaddr_get_port(&next) + 1);
        rtp_address(rtcp_source, &next);
    }
    std::unique_lock<std::mutex> guard(tap->log->lock);
    tap->ice = !param->src_addr;
    if (tap->ice && source[0]) {  // both ends use the same pair of candidates
        memcpy(tap->theirs[RtpTap::RTP], source, sizeof(source));
        if (tap->mux)
            memcpy(tap->theirs[RtpTap::RTCP], source, sizeof(source));
    }
    if (param->size > 1) {  // payload types 64 to 95 are RTCP (RFC 5761)
        const int type = ((const unsigned char *)param->pkt)[1] & 0x7F;
        const int kind = tap->mux && type >= 64 && type <= 95 ? RtpTap::RTCP
                                                              : RtpTap::RTP;
        rtp_copy(tap, false, kind, param->pkt, param->size, source);
    }
    void *user = tap->user;
    void (*cb)(void *, void *, pj_ssize_t) = tap->rtp_cb;
    void (*cb2)(pjmedia_tp_cb_param *) = tap->rtp_cb2;
    guard.unlock();
    if (cb2) {
        param->user_data = user;
        cb2(param);  // sets rem_switch for the transport below
        param->user_data = tap;
        if (param->rem_switch) {  // it sends to where this one came from now
            guard.lock();
            memcpy(tap->theirs[RtpTap::RTP], source, sizeof(source));
            if (tap->mux)
                memcpy(tap->theirs[RtpTap::RTCP], source, sizeof(source));
            else if (!tap->rtcp_heard)  // PJMEDIA guesses the next port
                memcpy(tap->theirs[RtpTap::RTCP], rtcp_source, sizeof(rtcp_source));
        }
    } else if (cb) {
        cb(user, param->pkt, param->size);
    }
}

static void rtcp_received(void *data, void *packet, pj_ssize_t size)
{
    RtpTap *tap = (RtpTap *)data;
    pjmedia_transport_info info;
    pjmedia_transport_info_init(&info);
    pjmedia_transport_get_info(tap->next, &info);
    std::unique_lock<std::mutex> guard(tap->log->lock);
    char source[64], *theirs = tap->theirs[RtpTap::RTCP];
    memcpy(source, theirs, sizeof(source));
    if (pj_sockaddr_has_addr(&info.src_rtcp_name)) {
        rtp_address(source, &info.src_rtcp_name);
        tap->rtcp_heard = true;
    }
    if (size > 0) {
        rtp_copy(tap, false, RtpTap::RTCP, packet, size, source);
        // PJMEDIA sends to a new source after this many packets from it
        tap->rtcp_moved = strcmp(source, theirs) ? tap->rtcp_moved + 1 : 0;
        if (tap->ice || tap->rtcp_moved >= PJMEDIA_RTCP_NAT_PROBATION_CNT) {
            memcpy(theirs, source, sizeof(source));
            tap->rtcp_moved = 0;
        }
    }
    void *user = tap->user;
    void (*cb)(void *, void *, pj_ssize_t) = tap->rtcp_cb;
    guard.unlock();
    if (cb)
        cb(user, packet, size);
}

static pj_status_t rtp_tap_get_info(pjmedia_transport *tp, pjmedia_transport_info *info)
{
    return pjmedia_transport_get_info(rtp_tap(tp)->next, info);
}

static pj_status_t rtp_tap_attach2(pjmedia_transport *tp,
                                   pjmedia_transport_attach_param *given)
{
    RtpTap *tap = rtp_tap(tp);
    pjmedia_transport_attach_param param = *given;
    pjmedia_transport_info info;
    pj_sockaddr rtcp = given->rem_rtcp;
    pjmedia_transport_info_init(&info);
    pjmedia_transport_get_info(tap->next, &info);
    if (!pj_sockaddr_has_addr(&rtcp) && pj_sockaddr_has_addr(&given->rem_addr)) {
        rtcp = given->rem_addr;
        pj_sockaddr_set_port(&rtcp, pj_sockaddr_get_port(&rtcp) + 1);
    }
    // The transports below decide on it the same way, but later, in attach2().
    const bool mux = pj_sockaddr_has_addr(&given->rem_addr) &&
                     pj_sockaddr_cmp(&given->rem_addr, &rtcp) == 0;
    {
        std::lock_guard<std::mutex> guard(tap->log->lock);
        tap->mux = mux;
        tap->rtcp_heard = tap->ice = false;
        tap->rtcp_moved = 0;
        rtp_address(tap->ours[RtpTap::RTP], &info.sock_info.rtp_addr_name);
        rtp_address(tap->ours[RtpTap::RTCP], mux ? &info.sock_info.rtp_addr_name
                                                 : &info.sock_info.rtcp_addr_name);
        rtp_address(tap->theirs[RtpTap::RTP], &given->rem_addr);
        rtp_address(tap->theirs[RtpTap::RTCP], &rtcp);
        tap->user = given->user_data;
        tap->rtp_cb = given->rtp_cb;
        tap->rtp_cb2 = given->rtp_cb2;
        tap->rtcp_cb = given->rtcp_cb;
    }
    param.user_data = tap;
    param.rtp_cb = NULL;
    param.rtp_cb2 = &rtp_received;
    param.rtcp_cb = &rtcp_received;
    return pjmedia_transport_attach2(tap->next, &param);
}

static void rtp_tap_detach(pjmedia_transport *tp, void *)
{
    RtpTap *tap = rtp_tap(tp);
    pjmedia_transport_detach(tap->next, tap);
    std::lock_guard<std::mutex> guard(tap->log->lock);
    tap->user = NULL;
    tap->rtp_cb = NULL;
    tap->rtp_cb2 = NULL;
    tap->rtcp_cb = NULL;
}

static pj_status_t rtp_tap_sent(RtpTap *tap, int kind, const void *packet,
                                size_t size, const char *peer, pj_status_t status)
{
    if (status == PJ_SUCCESS || status == PJ_EPENDING) {
        std::lock_guard<std::mutex> guard(tap->log->lock);
        rtp_copy(tap, true, kind, packet, size, peer ? peer : tap->theirs[kind]);
    }
    return status;
}

static pj_status_t rtp_tap_send_rtp(pjmedia_transport *tp, const void *packet,
                                    pj_size_t size)
{
    RtpTap *tap = rtp_tap(tp);
    return rtp_tap_sent(tap, RtpTap::RTP, packet, size, NULL,
                        pjmedia_transport_send_rtp(tap->next, packet, size));
}

static pj_status_t rtp_tap_send_rtcp(pjmedia_transport *tp, const void *packet,
                                     pj_size_t size)
{
    RtpTap *tap = rtp_tap(tp);
    return rtp_tap_sent(tap, RtpTap::RTCP, packet, size, NULL,
                        pjmedia_transport_send_rtcp(tap->next, packet, size));
}

static pj_status_t rtp_tap_send_rtcp2(pjmedia_transport *tp, const pj_sockaddr_t *addr,
                                      unsigned addr_len, const void *packet,
                                      pj_size_t size)
{
    RtpTap *tap = rtp_tap(tp);
    char peer[64];
    rtp_address(peer, addr);
    return rtp_tap_sent(tap, RtpTap::RTCP, packet, size, addr ? peer : NULL,
                        pjmedia_transport_send_rtcp2(tap->next, addr, addr_len,
                                                     packet, size));
}

static pj_status_t rtp_tap_media_create(pjmedia_transport *tp, pj_pool_t *pool,
                                        unsigned options,
                                        const pjmedia_sdp_session *remote,
                                        unsigned index)
{
    return pjmedia_transport_media_create(rtp_tap(tp)->next, pool, options, remote,
                                          index);
}

static pj_status_t rtp_tap_encode_sdp(pjmedia_transport *tp, pj_pool_t *pool,
                                      pjmedia_sdp_session *local,
                                      const pjmedia_sdp_session *remote,
                                      unsigned index)
{
    return pjmedia_transport_encode_sdp(rtp_tap(tp)->next, pool, local, remote, index);
}

static pj_status_t rtp_tap_media_start(pjmedia_transport *tp, pj_pool_t *pool,
                                       const pjmedia_sdp_session *local,
                                       const pjmedia_sdp_session *remote,
                                       unsigned index)
{
    return pjmedia_transport_media_start(rtp_tap(tp)->next, pool, local, remote, index);
}

static pj_status_t rtp_tap_media_stop(pjmedia_transport *tp)
{
    return pjmedia_transport_media_stop(rtp_tap(tp)->next);
}

static pj_status_t rtp_tap_simulate_lost(pjmedia_transport *tp, pjmedia_dir dir,
                                         unsigned percent)
{
    return pjmedia_transport_simulate_lost(rtp_tap(tp)->next, dir, percent);
}

static void rtp_tap_free(void *tap) { delete (RtpTap *)tap; }

static pj_status_t rtp_tap_destroy(pjmedia_transport *tp)
{
    RtpTap *tap = rtp_tap(tp);
    if (tap->close_next)
        pjmedia_transport_close(tap->next);
    if (tap->counted)
        pj_grp_lock_dec_ref(tap->grp_lock);  // the last one calls rtp_tap_free
    else
        rtp_tap_free(tap);
    return PJ_SUCCESS;
}

static pjmedia_transport_op rtp_tap_op = {
    &rtp_tap_get_info, NULL, &rtp_tap_detach, &rtp_tap_send_rtp, &rtp_tap_send_rtcp,
    &rtp_tap_send_rtcp2, &rtp_tap_media_create, &rtp_tap_encode_sdp,
    &rtp_tap_media_start, &rtp_tap_media_stop, &rtp_tap_simulate_lost,
    &rtp_tap_destroy, &rtp_tap_attach2
};
%}

// The RTP and RTCP packets of a call. add() goes in Call.onCreateMediaTransport;
// take() gives the records copied since the last one, from any thread.
%nothread RtpCapture::take;
%inline %{
class RtpCapture {
public:
    RtpCapture() : log(std::make_shared<RtpLog>()) {}

    void add(pj::OnCreateMediaTransportParam &prm)
    {
        pjmedia_transport *next = (pjmedia_transport *)prm.mediaTp;
        if (!next)
            return;
        RtpTap *tap = new RtpTap();
        pj_ansi_snprintf(tap->name, sizeof(tap->name), "rtptap%p", (void *)tap);
        tap->type = (pjmedia_transport_type)(PJMEDIA_TRANSPORT_TYPE_USER + 1);
        tap->op = &rtp_tap_op;
        tap->next = next;
        tap->close_next = (prm.flags & PJSUA_MED_TP_CLOSE_MEMBER) != 0;
        tap->log = log;
        if (next->grp_lock) {
            pj_grp_lock_add_ref(next->grp_lock);
            tap->grp_lock = next->grp_lock;
            tap->counted = true;
            pj_grp_lock_add_handler(next->grp_lock, NULL, tap, &rtp_tap_free);
        }
        prm.mediaTp = tap;
    }

    PyObject *take()
    {
        std::string data;
        {
            std::lock_guard<std::mutex> guard(log->lock);
            data.swap(log->data);
        }
        return PyBytes_FromStringAndSize(data.data(), (Py_ssize_t)data.size());
    }

private:
    std::shared_ptr<RtpLog> log;
};
%}

// The audio of a frame as bytes, in one copy. bytes(frame.buf) makes a Python
// int per byte: 200 us for 20 ms of audio, with the GIL held.
%nothread frameBytes;
%inline %{
PyObject *frameBytes(const pj::MediaFrame &frame)
{
    return PyBytes_FromStringAndSize(
        (const char *)frame.buf.data(), (Py_ssize_t)frame.buf.size());
}
%}

// The content of a message to send, from bytes: the std::string fields of
// SipTxOption take only str. `alone` sets the single body of the message;
// otherwise it is one more part of a multipart/mixed. GIL held: it reads them.
%nothread addBody;
%inline %{
PyObject *addBody(pj::SipTxOption &option, const std::string &type, PyObject *data,
                  const std::string &disposition, bool alone)
{
    char *bytes;
    Py_ssize_t size;
    if (PyBytes_AsStringAndSize(data, &bytes, &size))
        return NULL;
    if (alone) {
        option.contentType = type;
        option.msgBody.assign(bytes, (size_t)size);
    } else {
        pj::SipMultipartPart part;
        const size_t slash = type.find('/');  // the parameters go with the subtype
        part.contentType.type = type.substr(0, slash);
        part.contentType.subType = type.substr(slash + 1);
        part.body.assign(bytes, (size_t)size);
        if (!disposition.empty()) {
            pj::SipHeader header;
            header.hName = "Content-Disposition";
            header.hValue = disposition;
            part.headers.push_back(header);
        }
        option.multipartContentType.type = "multipart";
        option.multipartContentType.subType = "mixed";
        option.multipartParts.push_back(part);
    }
    Py_RETURN_NONE;
}
%}

%{
// pjsip_inv_answer() makes each answer from the last one, body included, and
// PJSUA wraps that body in a new multipart with the parts of the new answer.
// Once a response to an INVITE is printed (retransmissions send that buffer),
// leave in the message only the SDP: in a multipart the last part, if any; a
// single body is one the application gave, so it goes. Without this, a 180 with
// a body would be sent again inside the 200.
static void simple_phone_keep_sdp(pjsip_msg *msg)
{
    const pjsip_cseq_hdr *cseq = PJSIP_MSG_CSEQ_HDR(msg);
    pjsip_msg_body *body = msg->body;
    if (!cseq || cseq->method.id != PJSIP_INVITE_METHOD || !body)
        return;
    if (pj_stricmp2(&body->content_type.type, "multipart") != 0) {
        if (body->print_body == &pjsip_print_text_body)
            msg->body = NULL;
        return;
    }
    pjsip_multipart_part *part = pjsip_multipart_get_first_part(body), *next;
    if (!part)
        return;
    while ((next = pjsip_multipart_get_next_part(body, part)) != NULL)
        part = next;
    msg->body = part->body->print_body != &pjsip_print_text_body ? part->body : NULL;
}
%}

%{
#include <map>
#include <vector>

// Bodies the application gave (setReplyBodies) for the responses PJSIP sends
// by itself: the 200 to a BYE or a CANCEL, and the 487 to an INVITE, keyed by
// dialog: "Call-ID local-tag", the To tag of those responses. The hook below copies them into the pool of each message; the map
// is written from the engine thread and read under its lock.
struct ReplyBody {
    std::string type, data, disposition;
};
static std::mutex reply_lock;
static std::map<std::string, std::vector<ReplyBody>> reply_bodies;

static pjsip_msg_body *simple_phone_reply_body(pj_pool_t *pool,
                                               const ReplyBody &given)
{
    const size_t slash = given.type.find('/');  // the parameters go with the subtype
    const std::string type = slash == std::string::npos ? given.type
                                                        : given.type.substr(0, slash);
    const std::string subtype = slash == std::string::npos ? ""
                                                           : given.type.substr(slash + 1);
    pj_str_t top = {(char *)type.data(), (pj_ssize_t)type.size()};
    pj_str_t sub = {(char *)subtype.data(), (pj_ssize_t)subtype.size()};
    pj_str_t data = {(char *)given.data.data(), (pj_ssize_t)given.data.size()};
    return pjsip_msg_body_create(pool, &top, &sub, &data);
}

static pj_bool_t simple_phone_is_reply(const pjsip_msg *msg)
{
    const pjsip_cseq_hdr *cseq = PJSIP_MSG_CSEQ_HDR(msg);
    const int code = msg->type == PJSIP_RESPONSE_MSG ? msg->line.status.code : 0;
    if (!cseq || msg->body)  // never over a body that is already there
        return PJ_FALSE;
    if (cseq->method.id == PJSIP_BYE_METHOD || cseq->method.id == PJSIP_CANCEL_METHOD)
        return code == 200;
    return cseq->method.id == PJSIP_INVITE_METHOD && code == 487;
}

// Before the message is printed (mod-msg-print, priority 8): this module runs
// first. One body goes alone; two or more are multipart/mixed, as in addBody.
static pj_status_t simple_phone_add_reply(pjsip_tx_data *tdata)
{
    pjsip_msg *msg = tdata->msg;
    const pjsip_cid_hdr *cid = PJSIP_MSG_CID_HDR(msg);
    const pjsip_to_hdr *to = PJSIP_MSG_TO_HDR(msg);
    std::vector<ReplyBody> given;
    if (!cid || !to || !simple_phone_is_reply(msg))
        return PJ_SUCCESS;
    {
        std::lock_guard<std::mutex> guard(reply_lock);
        const auto found = reply_bodies.find(
            std::string(cid->id.ptr, cid->id.slen) + ' ' +
            std::string(to->tag.ptr, to->tag.slen));
        if (found == reply_bodies.end())
            return PJ_SUCCESS;
        given = found->second;
    }
    pjsip_media_type whole;
    pj_bzero(&whole, sizeof(whole));
    whole.type = pj_str((char *)"multipart");
    whole.subtype = pj_str((char *)"mixed");
    pj_list_init(&whole.param);
    pjsip_msg_body *parts = given.size() > 1 ? pjsip_multipart_create(tdata->pool, &whole, NULL) : NULL;
    pj_str_t name = pj_str((char *)"Content-Disposition");
    for (const ReplyBody &part : given) {
        pjsip_msg_body *body = simple_phone_reply_body(tdata->pool, part);
        if (!body)
            return PJ_ENOMEM;
        pjsip_hdr *owner = (pjsip_hdr *)&msg->hdr;
        if (parts) {
            pjsip_multipart_part *piece = pjsip_multipart_create_part(tdata->pool);
            piece->body = body;
            pjsip_multipart_add_part(tdata->pool, parts, piece);
            owner = &piece->hdr;
        } else {
            msg->body = body;
        }
        if (!part.disposition.empty()) {
            pj_str_t value = {(char *)part.disposition.data(),
                              (pj_ssize_t)part.disposition.size()};
            pjsip_generic_string_hdr *header =
                pjsip_generic_string_hdr_create(tdata->pool, &name, &value);
            if (!header)
                return PJ_ENOMEM;
            pj_list_push_back(owner, header);
        }
    }
    if (parts)
        msg->body = parts;
    return PJ_SUCCESS;
}

static pjsip_module reply_capture = {
    NULL, NULL, { (char *)"mod-simple-phone-reply", 22 }, -1,
    PJSIP_MOD_PRIORITY_TRANSPORT_LAYER + 1, NULL, NULL, NULL, NULL,
    NULL, NULL, NULL, &simple_phone_add_reply, NULL
};
%}

%{
static PyObject *sip_listener;  // called with each SIP message; see captureSip

static void sip_captured(bool sent, const char *transport, const char *host,
                         int port, const char *data, size_t size)
{
    char peer[PJ_INET6_ADDRSTRLEN + 10];
    pj_str_t name = pj_str((char *)host);
    pj_addr_str_print(&name, port, peer, sizeof(peer), 1);
    PyGILState_STATE gil = PyGILState_Ensure();
    if (sip_listener) {
        PyObject *result = PyObject_CallFunction(
            sip_listener, "NssN", PyBool_FromLong(sent), transport, peer,
            PyBytes_FromStringAndSize(data, (Py_ssize_t)size));
        if (!result)
            PyErr_WriteUnraisable(sip_listener);
        Py_XDECREF(result);
    }
    PyGILState_Release(gil);
}

static pj_bool_t sip_received(pjsip_rx_data *rdata)
{
    sip_captured(false, rdata->tp_info.transport->type_name,
                 rdata->pkt_info.src_name, rdata->pkt_info.src_port,
                 rdata->msg_info.msg_buf, rdata->msg_info.len);
    return PJ_FALSE;  // go on to the other modules
}

static pj_status_t sip_sent(pjsip_tx_data *tdata)
{
    sip_captured(true, tdata->tp_info.transport->type_name,
                 tdata->tp_info.dst_name, tdata->tp_info.dst_port,
                 tdata->buf.start, tdata->buf.cur - tdata->buf.start);
    return PJ_SUCCESS;
}

static pj_status_t sip_response_sent(pjsip_tx_data *tdata)
{
    sip_sent(tdata);
    simple_phone_keep_sdp(tdata->msg);
    return PJ_SUCCESS;
}

// Where PJSUA's own logger of messages sits: next to the transport.
static pjsip_module sip_capture = {
    NULL, NULL, { (char *)"mod-simple-phone-sip", 20 }, -1,
    PJSIP_MOD_PRIORITY_TRANSPORT_LAYER - 1, NULL, NULL, NULL, NULL,
    &sip_received, &sip_received, &sip_sent, &sip_response_sent, NULL
};
%}

// listener(sent, transport, peer, data) gets every SIP message as it was sent
// or received, in the thread that did it. Call after libInit, and with None
// after libDestroy, which takes the module out. Returns PJSIP's status.
%nothread captureSip;
%inline %{
int captureSip(PyObject *listener)
{
    Py_XDECREF(sip_listener);
    sip_listener = listener == Py_None ? NULL : listener;
    Py_XINCREF(sip_listener);
    if (sip_listener && sip_capture.id < 0) {
        pjsip_endpoint *endpt = pjsua_get_pjsip_endpt();
        int status = pjsip_endpt_register_module(endpt, &sip_capture);
        if (status == PJ_SUCCESS)
            status = pjsip_endpt_register_module(endpt, &reply_capture);
        return status;
    }
    return PJ_SUCCESS;
}
%}

// setReplyBodies(dialog, bodies) keeps, for the dialog "Call-ID local-tag", the
// bodies of the responses PJSIP sends by itself; each is (content_type, bytes,
// disposition). An empty list takes them away. clearReplyBodies(dialog) does
// the same at the end of the call.
%nothread setReplyBodies;
%inline %{
PyObject *setReplyBodies(const std::string &dialog, PyObject *bodies)
{
    PyObject *items = PySequence_Fast(bodies, "bodies must be a list");
    if (!items)
        return NULL;
    std::vector<ReplyBody> kept;
    for (Py_ssize_t i = 0; i < PySequence_Size(items); ++i) {
        const char *type, *disposition = "";
        char *data;
        PyObject *bytes, *header = NULL;
        Py_ssize_t size;
        ReplyBody body;
        // like addBody: bytes may hold a NUL, and the disposition is optional
        if (!PyArg_ParseTuple(PySequence_Fast_GET_ITEM(items, i), "sO|O",
                              &type, &bytes, &header) ||
            PyBytes_AsStringAndSize(bytes, &data, &size)) {
            Py_DECREF(items);
            return NULL;
        }
        if (header && !(disposition = PyUnicode_AsUTF8(header))) {
            Py_DECREF(items);
            return NULL;
        }
        body.type = type;
        body.data.assign(data, (size_t)size);
        body.disposition = disposition;
        kept.push_back(body);
    }
    {
        std::lock_guard<std::mutex> guard(reply_lock);
        if (kept.empty())
            reply_bodies.erase(dialog);
        else
            reply_bodies[dialog] = kept;
    }
    Py_DECREF(items);
    Py_RETURN_NONE;
}

void clearReplyBodies(const std::string &dialog)
{
    std::lock_guard<std::mutex> guard(reply_lock);
    reply_bodies.erase(dialog);
}
%}
