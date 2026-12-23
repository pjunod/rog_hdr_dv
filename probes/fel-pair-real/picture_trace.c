/* LD_PRELOAD shim: records which packet each decoded picture came from.
 * The player binary stays unmodified. Only HEVC decoders are traced.
 * An AU's identity is a hash of its enhancement-layer slice NAL: the base
 * packet carries it wrapped (type 63), the enhancement packet unwrapped. It
 * does not depend on timestamps. The shim borrows AVPacket.opaque and gives the
 * player's own value back on the frame; S lines end with that value. Output goes to $PICTURE_TRACE.
 * $ENHANCEMENT_DELAY_US slows the enhancement decoder by that much per packet,
 * which makes a late enhancement picture certain instead of a matter of load. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <libavcodec/avcodec.h>
#include <libavutil/pixdesc.h>

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static FILE *out;
enum { KEEP = 512 };  /* more packets than a decoder ever holds */
static struct { AVCodecContext *c; int64_t n; void *own[KEEP]; } tab[64];

#define REAL(name) ({ \
    static __typeof__(&name) real_##name; \
    if (!real_##name) \
        real_##name = (__typeof__(&name))dlsym(RTLD_NEXT, #name); \
    real_##name; })

static FILE *log_file(void)
{
    if (!out) {
        const char *path = getenv("PICTURE_TRACE");
        out = path ? fopen(path, "w") : stderr;
        if (!out) abort();
    }
    return out;
}

static int slot(AVCodecContext *c)
{
    for (int i = 0; i < 64; i++)
        if (tab[i].c == c) return i;
    for (int i = 0; i < 64; i++)
        if (!tab[i].c) { tab[i].c = c; tab[i].n = 0; return i; }
    abort();
}

static uint64_t hash(const uint8_t *p, size_t n)
{
    uint64_t h = 1469598103934665603ull ^ n;
    for (size_t i = 0; i < n; i++) h = (h ^ p[i]) * 1099511628211ull;
    return h;
}

/* First enhancement slice NAL. *wrapped tells which layer the packet is. */
static uint64_t identity(const AVPacket *k, int *wrapped)
{
    const uint8_t *p = k->data, *end = p + k->size;
    uint64_t plain = 0;
    int annexb = k->size > 4 && !p[0] && !p[1] && (p[2] == 1 || (!p[2] && p[3] == 1));
    *wrapped = 0;
    while (end - p > 6) {
        const uint8_t *nal, *next;
        if (annexb) {
            while (end - p > 3 && !(!p[0] && !p[1] && p[2] == 1)) p++;
            if (end - p <= 3) break;
            nal = p + 3;
            for (next = nal; end - next > 3 && !(!next[0] && !next[1] && next[2] <= 1); next++) ;
            if (end - next <= 3) next = end;
        } else {
            uint32_t n = (uint32_t)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3];
            nal = p + 4;
            if (n > (size_t)(end - nal)) break;
            next = nal + n;
        }
        if (next - nal > 4) {
            int type = nal[0] >> 1 & 63;
            if (type == 63 && (nal[2] >> 1 & 63) < 32) {
                *wrapped = 1;
                return hash(nal + 2, next - nal - 2);
            }
            if (type < 32 && !plain) plain = hash(nal, next - nal);
        }
        p = next;
    }
    return plain;
}

int avcodec_open2(AVCodecContext *c, const AVCodec *codec, AVDictionary **o)
{
    if (c->codec_id == AV_CODEC_ID_HEVC) c->flags |= AV_CODEC_FLAG_COPY_OPAQUE;
    return REAL(avcodec_open2)(c, codec, o);
}

int avcodec_send_packet(AVCodecContext *c, const AVPacket *k)
{
    if (c->codec_id != AV_CODEC_ID_HEVC || !k || !k->data)
        return REAL(avcodec_send_packet)(c, k);
    AVPacket *q = av_packet_clone(k);
    if (!q) return AVERROR(ENOMEM);
    pthread_mutex_lock(&lock);
    int s = slot(c);
    int64_t n = tab[s].n + 1;
    tab[s].own[n % KEEP] = k->opaque;
    pthread_mutex_unlock(&lock);
    q->opaque = (void *)(intptr_t)n;
    int r = REAL(avcodec_send_packet)(c, q);
    if (r >= 0) {
        int wrapped;
        uint64_t id = identity(k, &wrapped);
        pthread_mutex_lock(&lock);
        tab[s].n = n;
        fprintf(log_file(), "S %d %lld %lld %lld %d %016llx %d %llx\n", s, (long long)n,
                (long long)k->pts, (long long)k->dts, wrapped, (unsigned long long)id, k->size,
                (unsigned long long)(uintptr_t)k->opaque);
        pthread_mutex_unlock(&lock);
        const char *delay = getenv("ENHANCEMENT_DELAY_US");
        if (delay && !wrapped)
            usleep((useconds_t)atoi(delay));
    }
    av_packet_free(&q);
    return r;
}

int avcodec_receive_frame(AVCodecContext *c, AVFrame *f)
{
    int r = REAL(avcodec_receive_frame)(c, f);
    if (r >= 0 && c->codec_id == AV_CODEC_ID_HEVC) {
        pthread_mutex_lock(&lock);
        int s = slot(c);
        int64_t n = (intptr_t)f->opaque;
        fprintf(log_file(), "R %d %lld %lld %s\n", s, (long long)n,
                (long long)f->pts, av_get_pix_fmt_name(f->format));
        f->opaque = n > 0 ? tab[s].own[n % KEEP] : NULL;
        fflush(out);
        pthread_mutex_unlock(&lock);
    }
    return r;
}

void avcodec_flush_buffers(AVCodecContext *c)
{
    if (c->codec_id == AV_CODEC_ID_HEVC) {
        pthread_mutex_lock(&lock);
        fprintf(log_file(), "F %d\n", slot(c));
        pthread_mutex_unlock(&lock);
    }
    REAL(avcodec_flush_buffers)(c);
}

void avcodec_free_context(AVCodecContext **c)
{
    if (c && *c && (*c)->codec_id == AV_CODEC_ID_HEVC) {
        pthread_mutex_lock(&lock);
        int s = slot(*c);
        fprintf(log_file(), "X %d\n", s);
        fflush(out);
        tab[s].c = NULL;
        pthread_mutex_unlock(&lock);
    }
    REAL(avcodec_free_context)(c);
}
