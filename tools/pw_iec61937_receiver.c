// Virtual IEC 61937 receiver for bench captures.
//
// A PipeWire sink named "virt-rx" that accepts E-AC-3 or TrueHD passthrough
// at 192 kHz and writes every received byte to a file. Run it in a private
// PipeWire graph at 192 kHz with a support.node.driver in node.group "rx" as
// the clock, then play to it with --audio-device=pipewire/virt-rx.
//
//   cc -O2 -Wall -o pw_iec61937_receiver pw_iec61937_receiver.c \
//      $(pkg-config --cflags --libs libpipewire-0.3)
//   ./pw_iec61937_receiver capture.raw [quantum-frames]
//
// The realtime callback only copies each buffer into a memory ring; the main
// loop writes the ring to the file, so slow storage cannot make this sink miss
// graph cycles. A full ring, a failed write or a cycle carrying other than
// the quantum is reported, and the exit status is 1 if any bytes were lost.
// A buffer dropped between the player and this sink leaves no short cycle, so
// compare the player's own queued-sample count when a capture shows a short
// period.
#include <errno.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <spa/param/audio/format-utils.h>
#include <spa/param/audio/iec958.h>
#include <spa/param/buffers.h>
#include <spa/utils/ringbuffer.h>
#include <pipewire/pipewire.h>

#define RING_SIZE (1u << 24) // About 5 s of TrueHD at 3 MB/s; a power of two.
#define MAX_SHORT 200

static struct pw_main_loop *loop;
static struct pw_stream *stream;
static FILE *out;
static const char *out_path;
static bool write_failed;

static struct spa_ringbuffer ring = SPA_RINGBUFFER_INIT();
static uint8_t ring_data[RING_SIZE];

// Written by the realtime thread; read by the main loop.
static atomic_ullong total, cycles, empty, dropped;
static atomic_uint stride = 4;
static uint32_t quantum = 1024; // Set before the stream connects.

// Short cycles are recorded in the realtime thread and printed by the main loop.
static struct { unsigned long long cycle, byte; uint32_t got; } shorts[MAX_SHORT];
static atomic_uint short_count; // Total short cycles seen.
static atomic_uint short_published; // Entries of shorts[] filled in.
static unsigned short_printed;

static void ring_push(const void *src, uint32_t n)
{
    uint32_t index;
    int32_t filled = spa_ringbuffer_get_write_index(&ring, &index);
    if (filled < 0 || (uint64_t)filled + n > RING_SIZE) {
        dropped += n;
        return;
    }
    spa_ringbuffer_write_data(&ring, ring_data, RING_SIZE, index & (RING_SIZE - 1), src, n);
    spa_ringbuffer_write_update(&ring, index + n);
}

static void on_process(void *userdata)
{
    (void)userdata;
    struct pw_buffer *b = pw_stream_dequeue_buffer(stream);
    unsigned long long cycle = ++cycles;
    if (!b) {
        empty++;
        return;
    }
    struct spa_buffer *buf = b->buffer;
    uint32_t got = 0;
    for (uint32_t i = 0; i < buf->n_datas; i++) {
        struct spa_data *d = &buf->datas[i];
        if (!d->data || !d->chunk)
            continue;
        uint32_t off = SPA_MIN(d->chunk->offset, d->maxsize);
        uint32_t size = SPA_MIN(d->chunk->size, d->maxsize - off);
        ring_push(SPA_PTROFF(d->data, off, void), size);
        got += size;
    }
    unsigned long long before = atomic_fetch_add(&total, got);
    if (got != quantum * stride) {
        unsigned n = atomic_fetch_add(&short_count, 1);
        if (n < MAX_SHORT) {
            shorts[n].cycle = cycle;
            shorts[n].byte = before;
            shorts[n].got = got;
            atomic_store(&short_published, n + 1);
        }
    }
    pw_stream_queue_buffer(stream, b);
}

// Writes everything queued in the ring; returns -1 once a write fails.
static int drain(void)
{
    uint32_t index;
    int32_t avail = spa_ringbuffer_get_read_index(&ring, &index);
    while (avail > 0) {
        uint32_t off = index & (RING_SIZE - 1);
        uint32_t n = SPA_MIN((uint32_t)avail, RING_SIZE - off);
        if (fwrite(ring_data + off, 1, n, out) != n)
            return -1;
        index += n;
        avail -= (int32_t)n;
        spa_ringbuffer_read_update(&ring, index);
    }
    return 0;
}

static void report_shorts(void)
{
    unsigned published = atomic_load(&short_published);
    for (; short_printed < published; short_printed++)
        fprintf(stderr, "receiver: cycle %llu at byte %llu carried %u of %u bytes\n",
                shorts[short_printed].cycle, shorts[short_printed].byte,
                shorts[short_printed].got, quantum * atomic_load(&stride));
}

static void on_timer(void *data, uint64_t expirations)
{
    (void)data;
    (void)expirations;
    report_shorts();
    if (!write_failed && drain() < 0) {
        write_failed = true;
        fprintf(stderr, "receiver: writing %s: %s\n", out_path, strerror(errno));
        pw_main_loop_quit(loop);
    }
}

static void on_param_changed(void *userdata, uint32_t id, const struct spa_pod *param)
{
    (void)userdata;
    struct spa_audio_info_iec958 info;
    if (!param || id != SPA_PARAM_Format ||
        spa_format_audio_iec958_parse(param, &info) < 0)
        return;
    bool truehd = info.codec == SPA_AUDIO_IEC958_CODEC_TRUEHD;
    fprintf(stderr, "receiver: %s at %u Hz\n", truehd ? "TrueHD" : "E-AC-3", info.rate);
    // Eight 16-bit channels for TrueHD (HBR), two for E-AC-3.
    uint32_t s = truehd ? 16 : 4;
    atomic_store(&stride, s);
    uint8_t space[256];
    struct spa_pod_builder pb = SPA_POD_BUILDER_INIT(space, sizeof(space));
    const struct spa_pod *params[1];
    params[0] = spa_pod_builder_add_object(&pb, SPA_TYPE_OBJECT_ParamBuffers, SPA_PARAM_Buffers,
        SPA_PARAM_BUFFERS_buffers, SPA_POD_CHOICE_RANGE_Int(8, 2, 64),
        SPA_PARAM_BUFFERS_blocks, SPA_POD_Int(1),
        SPA_PARAM_BUFFERS_size, SPA_POD_CHOICE_RANGE_Int(s * 16384, s * 1024, INT32_MAX),
        SPA_PARAM_BUFFERS_stride, SPA_POD_Int(s));
    pw_stream_update_params(stream, params, 1);
}

static const struct pw_stream_events events = {
    PW_VERSION_STREAM_EVENTS,
    .process = on_process,
    .param_changed = on_param_changed,
};

static void on_signal(void *data, int signal_number)
{
    (void)data;
    (void)signal_number;
    pw_main_loop_quit(loop);
}

int main(int argc, char **argv)
{
    if (argc < 2 || argc > 3) {
        fprintf(stderr, "usage: %s capture.raw [quantum-frames]\n", argv[0]);
        return 2;
    }
    if (argc == 3) {
        char *end;
        errno = 0;
        unsigned long q = strtoul(argv[2], &end, 10);
        if (errno || end == argv[2] || *end || q == 0 || q > 65536) {
            fprintf(stderr, "quantum must be 1 to 65536 frames, not %s\n", argv[2]);
            return 2;
        }
        quantum = (uint32_t)q;
    }
    out_path = argv[1];
    out = fopen(out_path, "wb");
    if (!out) {
        perror(out_path);
        return 1;
    }
    pw_init(&argc, &argv);
    loop = pw_main_loop_new(NULL);
    if (!loop) {
        fprintf(stderr, "receiver: cannot create the main loop\n");
        return 1;
    }
    struct pw_loop *l = pw_main_loop_get_loop(loop);
    pw_loop_add_signal(l, SIGINT, on_signal, NULL);
    pw_loop_add_signal(l, SIGTERM, on_signal, NULL);
    struct spa_source *timer = pw_loop_add_timer(l, on_timer, NULL);
    struct timespec period = { 0, 10 * SPA_NSEC_PER_MSEC };
    if (!timer || pw_loop_update_timer(l, timer, &period, &period, false) < 0) {
        fprintf(stderr, "receiver: cannot start the write timer\n");
        return 1;
    }
    stream = pw_stream_new_simple(l, "virt-rx",
        pw_properties_new(PW_KEY_MEDIA_TYPE, "Audio", PW_KEY_MEDIA_CLASS, "Audio/Sink",
                          PW_KEY_NODE_NAME, "virt-rx", PW_KEY_NODE_DESCRIPTION, "virtual receiver",
                          PW_KEY_NODE_GROUP, "rx", NULL),
        &events, NULL);
    if (!stream) {
        fprintf(stderr, "receiver: cannot create the stream: %s\n", strerror(errno));
        return 1;
    }
    uint8_t space[1024];
    struct spa_pod_builder pb = SPA_POD_BUILDER_INIT(space, sizeof(space));
    const struct spa_pod *params[1];
    params[0] = spa_pod_builder_add_object(&pb, SPA_TYPE_OBJECT_Format, SPA_PARAM_EnumFormat,
        SPA_FORMAT_mediaType, SPA_POD_Id(SPA_MEDIA_TYPE_audio),
        SPA_FORMAT_mediaSubtype, SPA_POD_Id(SPA_MEDIA_SUBTYPE_iec958),
        SPA_FORMAT_AUDIO_iec958Codec, SPA_POD_CHOICE_ENUM_Id(3, SPA_AUDIO_IEC958_CODEC_EAC3,
                                                            SPA_AUDIO_IEC958_CODEC_EAC3,
                                                            SPA_AUDIO_IEC958_CODEC_TRUEHD),
        SPA_FORMAT_AUDIO_rate, SPA_POD_Int(192000));
    int res = pw_stream_connect(stream, PW_DIRECTION_INPUT, PW_ID_ANY,
                                PW_STREAM_FLAG_MAP_BUFFERS | PW_STREAM_FLAG_RT_PROCESS, params, 1);
    if (res < 0) {
        fprintf(stderr, "receiver: cannot connect the stream: %s\n", strerror(-res));
        return 1;
    }
    pw_main_loop_run(loop);
    pw_stream_destroy(stream);
    report_shorts();
    if (!write_failed && drain() < 0) {
        write_failed = true;
        fprintf(stderr, "receiver: writing %s: %s\n", out_path, strerror(errno));
    }
    if (fclose(out) != 0 && !write_failed) {
        write_failed = true;
        fprintf(stderr, "receiver: closing %s: %s\n", out_path, strerror(errno));
    }
    pw_loop_destroy_source(l, timer);
    pw_main_loop_destroy(loop);
    unsigned long long lost = atomic_load(&dropped);
    fprintf(stderr, "receiver: %llu bytes in %llu cycles, %llu without a buffer, %u short, "
            "%llu dropped by a full ring\n", atomic_load(&total), atomic_load(&cycles),
            atomic_load(&empty), atomic_load(&short_count), lost);
    pw_deinit();
    return write_failed || lost ? 1 : 0;
}
