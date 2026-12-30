/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Part of dp_rx.c: the two counts of pong_counts.h. */

static struct {
	struct pong_firmware_counts firmware;
	u32 answers, group, all, unopened, faults;
} pong_counts;

void pong_counts_answer(struct ath11k_base *ab, struct sk_buff *skb)
{
	const struct ath11k_htt_extd_stats_msg *msg = (const void *)skb->data;
	u32 len;

	if (skb->len < sizeof(*msg))
		return;
	len = min_t(u32, FIELD_GET(HTT_T2H_EXT_STATS_INFO1_LENGTH, msg->info1), skb->len - sizeof(*msg));
	if (pong_counts_read(msg->data, len, &pong_counts.firmware))
		pong_counts.answers++;
}

void pong_counts_group(const unsigned char *to, int decrypted, unsigned int faults)
{
	if (is_broadcast_ether_addr(to))
		pong_counts.all++;
	else
		pong_counts.group++;
	pong_counts.unopened += !decrypted;
	pong_counts.faults |= faults;
}

/* "chip: to all N groups N unopened N faults 0xN; firmware N: whole N broken N, kept to all N groups N single N dropped N local N" */
void pong_counts_text(char *out, int n)
{
	const struct pong_firmware_counts *f = &pong_counts.firmware;

	scnprintf(out, n, "to all %u groups %u unopened %u faults %x; fw%u %u/%u kept all %u groups %u one %u drop %u local %u", pong_counts.all,
		  pong_counts.group, pong_counts.unopened, pong_counts.faults, pong_counts.answers, f->whole, f->broken, f->all, f->group,
		  f->single, f->dropped, f->kept);
}
