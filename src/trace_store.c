/* trace_store.c -- TRACE-only persistent snapshot in the otherwise-unused LOG area.
 *
 * Twenty-four independently erasable 1 KiB slots. A slot's 64-byte header is
 * written LAST, so an interrupted erase/program never makes a partial snapshot valid.
 * This module is called only from the post-acknowledgement power-down path.
 */
#include "trace.h"
#include "nvm.h"
#include <stddef.h>
#include <stdint.h>

#define TRACE_STORE_MAGIC   0x45545243u /* "CRTE" */
#define TRACE_STORE_VERSION 2u
#define TRACE_STORE_SLOTS   24u
#define TRACE_STORE_SLOT_SIZE ((NVM_LOG_END - NVM_LOG_BASE) / TRACE_STORE_SLOTS)
#define TRACE_STORE_HEADER_SIZE NVM_PAGE_SIZE
#define TRACE_STORE_MAX_RECORDS 80u
#define TRACE_STORE_DATA_SIZE (TRACE_STORE_MAX_RECORDS * sizeof(struct trace_record))
#define TRACE_STORE_SLOT_ROWS (TRACE_STORE_SLOT_SIZE / NVM_ROW_SIZE)

typedef char trace_record_must_be_12_bytes[(sizeof(struct trace_record) == 12u) ? 1 : -1];
typedef char trace_slot_must_be_row_aligned[(TRACE_STORE_SLOT_SIZE % NVM_ROW_SIZE == 0u) ? 1 : -1];
typedef char trace_data_must_fit_slot[(TRACE_STORE_HEADER_SIZE + TRACE_STORE_DATA_SIZE <= TRACE_STORE_SLOT_SIZE) ? 1 : -1];

static uint32_t g_last_saved_write_count;

static uint32_t crc32_update(uint32_t crc, uint8_t byte)
{
    unsigned bit;
    crc ^= byte;
    for (bit = 0; bit < 8; bit++) {
        crc = (crc >> 1) ^ (0xEDB88320u & (uint32_t)-(int32_t)(crc & 1u));
    }
    return crc;
}

static uint32_t crc32_bytes(const uint8_t *data, uint32_t length)
{
    uint32_t crc = 0xFFFFFFFFu;
    uint32_t i;
    for (i = 0; i < length; i++) crc = crc32_update(crc, data[i]);
    return crc ^ 0xFFFFFFFFu;
}

static uint32_t slot_base(unsigned slot)
{
    return NVM_LOG_BASE + (uint32_t)slot * TRACE_STORE_SLOT_SIZE;
}

static int read_header(unsigned slot, uint32_t words[16])
{
    if (!nvm_trace_read(slot_base(slot), words, 16u)) return 0;
    if (words[0] != TRACE_STORE_MAGIC || words[1] != TRACE_STORE_VERSION
        || words[2] == 0u || words[3] == 0u || words[3] > TRACE_STORE_MAX_RECORDS
        || words[5] != words[3]) return 0;
    return words[12] == crc32_bytes((const uint8_t *)words, 12u * sizeof(uint32_t));
}

static void find_next_slot(unsigned *slot, uint32_t *sequence)
{
    uint32_t h[16], newest = 0;
    unsigned i, newest_slot = TRACE_STORE_SLOTS - 1u;
    int found = 0;

    for (i = 0; i < TRACE_STORE_SLOTS; i++) {
        if (read_header(i, h)) {
            if (!found || (int32_t)(h[2] - newest) > 0) {
                newest = h[2];
                newest_slot = i;
                found = 1;
            }
        }
    }
    *slot = found ? (newest_slot + 1u) % TRACE_STORE_SLOTS : 0u;
    *sequence = found ? newest + 1u : 1u;
}

static uint32_t selected_record_byte(uint32_t logical_byte, uint32_t first,
                                     const uint16_t selected[TRACE_STORE_MAX_RECORDS])
{
    uint32_t record_index = logical_byte / sizeof(struct trace_record);
    uint32_t byte_index = logical_byte % sizeof(struct trace_record);
    uint32_t physical = (first + selected[record_index]) % TRACE_CAPACITY;
    const uint8_t *p = (const uint8_t *)&g_trace.records[physical];
    return p[byte_index];
}

/*
 * Select every event marker and distribute the remaining record budget evenly
 * across SAMPLEs. The first and last SAMPLE are retained whenever at least two
 * SAMPLE slots are available. The selected logical ring offsets stay chronological.
 *
 * If a pathological ring contains more than 80 markers, retain the newest 80
 * markers rather than silently replacing them with samples.
 */
static uint32_t select_records(uint32_t first, uint16_t selected[TRACE_STORE_MAX_RECORDS])
{
    uint32_t i, marker_count = 0u, sample_count = 0u;
    uint32_t marker_seen = 0u, sample_seen = 0u, sample_quota, out = 0u;

    for (i = 0; i < g_trace.retained_count; i++) {
        const struct trace_record *r =
            &g_trace.records[(first + i) % TRACE_CAPACITY];
        if (r->kind == TRACE_SAMPLE) sample_count++;
        else if (r->kind != 0u) marker_count++;
    }

    if (marker_count > TRACE_STORE_MAX_RECORDS) {
        uint32_t skip = marker_count - TRACE_STORE_MAX_RECORDS;
        for (i = 0; i < g_trace.retained_count; i++) {
            const struct trace_record *r =
                &g_trace.records[(first + i) % TRACE_CAPACITY];
            if (r->kind != TRACE_SAMPLE && r->kind != 0u) {
                if (marker_seen++ >= skip) selected[out++] = (uint16_t)i;
            }
        }
        return out;
    }

    sample_quota = TRACE_STORE_MAX_RECORDS - marker_count;
    if (sample_quota > sample_count) sample_quota = sample_count;

    for (i = 0; i < g_trace.retained_count; i++) {
        const struct trace_record *r =
            &g_trace.records[(first + i) % TRACE_CAPACITY];
        if (r->kind == TRACE_SAMPLE) {
            int keep = 0;
            if (sample_quota >= sample_count) keep = 1;
            else if (sample_quota == 1u) keep = (sample_seen == sample_count / 2u);
            else if (sample_quota > 1u) {
                uint32_t bucket = (sample_seen * (sample_quota - 1u)
                                  + (sample_count - 1u) / 2u) / (sample_count - 1u);
                uint32_t previous = sample_seen == 0u ? 0u
                    : ((sample_seen - 1u) * (sample_quota - 1u)
                       + (sample_count - 1u) / 2u) / (sample_count - 1u);
                keep = (sample_seen == 0u || bucket != previous);
            }
            if (keep && out < TRACE_STORE_MAX_RECORDS) selected[out++] = (uint16_t)i;
            sample_seen++;
        } else if (r->kind != 0u) {
            selected[out++] = (uint16_t)i;
            marker_seen++;
        }
    }
    return out;
}

static int readback_crc(uint32_t base, uint32_t length, uint32_t *result)
{
    uint32_t page[16], crc = 0xFFFFFFFFu, offset, i;
    for (offset = 0; offset < length; offset += NVM_PAGE_SIZE) {
        if (!nvm_trace_read(base + offset, page, 16u)) return 0;
        for (i = 0; i < NVM_PAGE_SIZE && offset + i < length; i++)
            crc = crc32_update(crc, ((const uint8_t *)page)[i]);
    }
    *result = crc ^ 0xFFFFFFFFu;
    return 1;
}

/* Returns 1 only after the final, CRC-protected header page is committed. */
int trace_save(void)
{
    uint32_t header[16], page[16], crc = 0xFFFFFFFFu;
    uint16_t selected[TRACE_STORE_MAX_RECORDS];
    uint32_t count, first, i, j, page_no, total_bytes, data_pages;
    unsigned slot, row;
    uint32_t sequence;

    if (g_trace.retained_count == 0u || g_trace.write_count == g_last_saved_write_count) return 0;

    /* Start with the oldest record still present in the RAM ring, not the newest
     * 80 records. Markers are mandatory; SAMPLEs fill the remaining flash budget. */
    first = g_trace.write_count - g_trace.retained_count;
    count = select_records(first, selected);
    if (count == 0u || count > TRACE_STORE_MAX_RECORDS) return 0;

    total_bytes = count * (uint32_t)sizeof(struct trace_record);
    data_pages = (total_bytes + NVM_PAGE_SIZE - 1u) / NVM_PAGE_SIZE;

    /* Compute CRC over the exact selected chronological stream before flash I/O. */
    for (i = 0; i < total_bytes; i++)
        crc = crc32_update(crc, (uint8_t)selected_record_byte(i, first, selected));
    crc ^= 0xFFFFFFFFu;

    find_next_slot(&slot, &sequence);

    /* Erase exactly one 1 KiB slot (4 rows); never touch CFG or bootloader. */
    for (row = 0; row < TRACE_STORE_SLOT_ROWS; row++) {
        if (!nvm_trace_erase_row(slot_base(slot) + row * NVM_ROW_SIZE)) return 0;
    }

    /* Program selected records, one complete 64-byte page at a time.
     * Unused tail bytes remain erased (0xFF). */
    for (page_no = 0; page_no < data_pages; page_no++) {
        for (j = 0; j < 16; j++) page[j] = 0xFFFFFFFFu;
        for (j = 0; j < NVM_PAGE_SIZE; j++) {
            uint32_t offset = page_no * NVM_PAGE_SIZE + j;
            if (offset < total_bytes)
                ((uint8_t *)page)[j] =
                    (uint8_t)selected_record_byte(offset, first, selected);
        }
        if (!nvm_trace_write(slot_base(slot) + TRACE_STORE_HEADER_SIZE
                             + page_no * NVM_PAGE_SIZE, page, 16u)) return 0;
    }

    /* Verify the programmed data before making the slot visible. */
    {
        uint32_t verify_crc;
        if (!readback_crc(slot_base(slot) + TRACE_STORE_HEADER_SIZE, total_bytes, &verify_crc)
            || verify_crc != crc) return 0;
    }

    /* Commit marker/header is last. Header CRC excludes word 12 itself. */
    for (i = 0; i < 16; i++) header[i] = 0xFFFFFFFFu;
    header[0]  = TRACE_STORE_MAGIC;
    header[1]  = TRACE_STORE_VERSION;
    header[2]  = sequence;
    header[3]  = count;
    header[4]  = g_trace.write_count;
    header[5]  = count;
    header[6]  = g_trace.overwritten_count;
    header[7]  = g_trace.dropped;
    header[8]  = g_trace.session;
    header[9]  = g_trace.session_first;
    header[10] = g_trace.start_us;
    header[11] = crc;
    header[12] = crc32_bytes((const uint8_t *)header, 12u * sizeof(uint32_t));
    if (!nvm_trace_write(slot_base(slot), header, 16u)) return 0;
    {
        uint32_t verify[16];
        if (!read_header(slot, verify) || verify[2] != sequence
            || verify[3] != count || verify[11] != crc) return 0;
    }
    g_last_saved_write_count = g_trace.write_count;
    return 1;
}
