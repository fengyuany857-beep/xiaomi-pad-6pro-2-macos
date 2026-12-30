/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Frames the chip's reorder unit (REO) refuses; part of dp_rx.c.
 *
 * The unit keeps a window of sequence numbers for each traffic identifier and hands a frame outside it to its error ring, which ath11k
 * empties without a look. If the window and the access point's numbers ever part, everything sent to this station is lost until the
 * numbers come round again: on 0.1.16 (2026-12-29) no answer of the router to 393 ARP requests arrived for 625 s after the join, and
 * then everything worked at once. Whether that was the reason is not known: ath11k counts these errors and shows them nowhere. So
 * they are shown now ("reo" in the log's "tx" line), and handled as Qualcomm's own driver does: the frames a network cannot be used
 * without go up all the same, and the queue is told to take its next frame as a new start. A frame refused for its packet number (a
 * repetition of an old one, perhaps an attack) stays refused. */

#define PONG_REORDER_HELD 16

struct pong_reorder_round {
	struct sk_buff_head vital;
	struct { u16 peer; u8 tid; } restart[4];
	unsigned int restarts;
};

static struct {
	struct pong_reorder_queue queue[PONG_REORDER_QUEUES];
	u32 delivered, restarted;
} pong_reorder;

static bool pong_reorder_outside(enum hal_reo_dest_ring_error_code code)
{
	return code == HAL_REO_DEST_RING_ERROR_CODE_FRAME_2K_JUMP || code == HAL_REO_DEST_RING_ERROR_CODE_FRAME_OOR ||
	       code == HAL_REO_DEST_RING_ERROR_CODE_2K_ERR_FLAG_SET;
}

/* An entry of the error ring, before its buffers are given back. True: the frame was outside the window. */
static bool pong_reorder_entry(struct pong_reorder_round *round, const struct hal_reo_dest_ring *entry)
{
	const u16 peer = FIELD_GET(RX_MPDU_DESC_META_DATA_PEER_ID, entry->rx_mpdu_info.meta_data);
	const u8 tid = FIELD_GET(HAL_REO_DEST_RING_INFO0_RX_QUEUE_NUM, entry->info0);

	if (FIELD_GET(HAL_REO_DEST_RING_INFO0_PUSH_REASON, entry->info0) != HAL_REO_DEST_RING_PUSH_REASON_ERR_DETECTED ||
	    !pong_reorder_outside(FIELD_GET(HAL_REO_DEST_RING_INFO0_ERROR_CODE, entry->info0)))
		return false;
	if (tid < PONG_REORDER_QUEUES && round->restarts < ARRAY_SIZE(round->restart) &&
	    pong_reorder_refused(&pong_reorder.queue[tid], peer,
				 FIELD_GET(RX_MPDU_DESC_INFO0_SEQ_NUM, entry->rx_mpdu_info.info0), ktime_get_ns() / 1000000ULL)) {
		round->restart[round->restarts].peer = peer;
		round->restart[round->restarts++].tid = tid;
	}
	return true;
}

/* A buffer of such an entry, off the ring and unmapped. True: it is kept and goes up after the ring's lock is given back. */
static bool pong_reorder_keep(struct ath11k *ar, struct pong_reorder_round *round, struct sk_buff *msdu, const struct hal_reo_dest_ring *entry)
{
	struct ath11k_base *ab = ar->ab;
	struct hal_rx_desc *desc = (struct hal_rx_desc *)msdu->data;
	struct ath11k_skb_rxcb *rxcb = ATH11K_SKB_RXCB(msdu);
	const u32 len = ath11k_dp_rx_h_msdu_start_msdu_len(ab, desc);
	const u32 at = ab->hw_params.hal_desc_sz + ath11k_dp_rx_h_msdu_end_l3pad(ab, desc);

	if (skb_queue_len(&round->vital) >= PONG_REORDER_HELD || at + len > DP_RX_BUFFER_SIZE ||
	    ath11k_dp_rx_h_msdu_start_decap_type(ab, desc) != DP_RX_DECAP_TYPE_ETHERNET2_DIX ||
	    ath11k_dp_rx_h_attn_mpdu_err(ath11k_dp_rx_get_attention(ab, desc)) || !pong_reorder_vital(msdu->data + at, len))
		return false;
	memset(rxcb, 0, sizeof(*rxcb));
	rxcb->is_first_msdu = ath11k_dp_rx_h_msdu_end_first_msdu(ab, desc);
	rxcb->is_last_msdu = ath11k_dp_rx_h_msdu_end_last_msdu(ab, desc);
	rxcb->peer_id = FIELD_GET(RX_MPDU_DESC_META_DATA_PEER_ID, entry->rx_mpdu_info.meta_data);
	rxcb->seq_no = FIELD_GET(RX_MPDU_DESC_INFO0_SEQ_NUM, entry->rx_mpdu_info.info0);
	rxcb->tid = FIELD_GET(HAL_REO_DEST_RING_INFO0_RX_QUEUE_NUM, entry->info0);
	__skb_queue_tail(&round->vital, msdu);
	return true;
}

/* After the ring: its lock is given back. */
static void pong_reorder_finish(struct ath11k_base *ab, struct napi_struct *napi, struct pong_reorder_round *round)
{
	struct ath11k *ar = ab->pdevs[0].ar;
	struct sk_buff *msdu;
	unsigned int i;

	rcu_read_lock();
	while ((msdu = __skb_dequeue(&round->vital))) {
		struct ieee80211_rx_status status = {};
		struct sk_buff_head none;

		__skb_queue_head_init(&none);
		if (!rcu_dereference(ab->pdevs_active[ar->pdev_idx]) || ath11k_dp_rx_process_msdu(ar, msdu, &none, &status)) {
			dev_kfree_skb_any(msdu);
			continue;
		}
		pong_reorder.delivered++;
		ath11k_dp_rx_deliver_msdu(ar, napi, msdu, &status);
	}
	rcu_read_unlock();
	for (i = 0; i < round->restarts; i++) {
		const u8 tid = round->restart[i].tid;
		struct ath11k_hal_reo_cmd cmd = {};
		struct ath11k_peer *peer;
		int ret = -ENOENT;

		/* No first number is valid (SVLD 0): the unit takes the next frame's. The mark of a jump of 2048, which refuses all that
		 * follows, goes with it. */
		spin_lock_bh(&ab->base_lock);
		peer = ath11k_peer_find_by_id(ab, round->restart[i].peer);
		if (peer && peer->rx_tid[tid].active) {
			cmd.addr_lo = lower_32_bits(peer->rx_tid[tid].paddr);
			cmd.addr_hi = upper_32_bits(peer->rx_tid[tid].paddr);
			cmd.flag = HAL_REO_CMD_FLG_NEED_STATUS;
			cmd.upd0 = HAL_REO_CMD_UPD0_SVLD | HAL_REO_CMD_UPD0_SEQ_2K_ERR;
			ret = ath11k_dp_tx_send_reo_cmd(ab, &peer->rx_tid[tid], HAL_REO_CMD_UPDATE_RX_QUEUE, &cmd, NULL);
		}
		spin_unlock_bh(&ab->base_lock);
		if (++pong_reorder.restarted <= 16)
			ath11k_warn(ab, "frames of traffic id %u were outside the window, last number %u: a new start (%d)\n", tid,
				    pong_reorder.queue[tid].seq, ret);
	}
}

/* "reo=code:count,... kept=N restarted=N", codes as in enum hal_reo_dest_ring_error_code, and the receive engine's errors. */
void pong_reorder_state(struct ath11k_base *ab, char *out, int n)
{
	const struct ath11k_soc_dp_stats *s = &ab->soc_stats;
	int at = scnprintf(out, n, "reo=");
	unsigned int i;

	for (i = 0; i < ARRAY_SIZE(s->reo_error); i++)
		if (s->reo_error[i])
			at += scnprintf(out + at, n - at, "%u:%u,", i, s->reo_error[i]);
	at += scnprintf(out + at, n - at, " kept=%u restarted=%u rxdma=", pong_reorder.delivered, pong_reorder.restarted);
	for (i = 0; i < ARRAY_SIZE(s->rxdma_error); i++)
		if (s->rxdma_error[i])
			at += scnprintf(out + at, n - at, "%u:%u,", i, s->rxdma_error[i]);
}
