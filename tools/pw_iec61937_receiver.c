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
// The capture holds what the graph delivered. A cycle that delivers a size
// other than the quantum is reported on stderr; a buffer dropped between the
// player and this sink leaves no short cycle, so compare the player's own
// queued-sample count when a capture shows a short period.
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <spa/param/audio/format-utils.h>
#include <spa/param/audio/iec958.h>
#include <spa/param/buffers.h>
#include <pipewire/pipewire.h>

static struct pw_main_loop *loop;
static struct pw_stream *stream;
static FILE *out;
static unsigned long long total, cycles, empty, short_cycles;
static uint32_t stride = 4, quantum = 1024;

static void on_process(void *userdata)
{
    (void)userdata;
    struct pw_buffer *b = pw_stream_dequeue_buffer(stream);
    cycles++;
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
        fwrite(SPA_PTROFF(d->data, off, void), 1, size, out);
        total += size;
        got += size;
    }
    if (got != quantum * stride && short_cycles++ < 200)
        fprintf(stderr, "receiver: cycle %llu at byte %llu carried %u of %u bytes\n",
                cycles, total - got, got, quantum * stride);
    pw_stream_queue_buffer(stream, b);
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
    stride = truehd ? 16 : 4;
    uint8_t space[256];
    struct spa_pod_builder pb = SPA_POD_BUILDER_INIT(space, sizeof(space));
    const struct spa_pod *params[1];
    params[0] = spa_pod_builder_add_object(&pb, SPA_TYPE_OBJECT_ParamBuffers, SPA_PARAM_Buffers,
        SPA_PARAM_BUFFERS_buffers, SPA_POD_CHOICE_RANGE_Int(8, 2, 64),
        SPA_PARAM_BUFFERS_blocks, SPA_POD_Int(1),
        SPA_PARAM_BUFFERS_size, SPA_POD_CHOICE_RANGE_Int(stride * 16384, stride * 1024, INT32_MAX),
        SPA_PARAM_BUFFERS_stride, SPA_POD_Int(stride));
    pw_stream_update_params(stream, params, 1);
}

static const struct pw_stream_events events = {
    PW_VERSION_STREAM_EVENTS,
    .process = on_process,
    .param_changed = on_param_changed,
};

static void quit(int sig)
{
    (void)sig;
    pw_main_loop_quit(loop);
}

int main(int argc, char **argv)
{
    if (argc < 2 || argc > 3) {
        fprintf(stderr, "usage: %s capture.raw [quantum-frames]\n", argv[0]);
        return 2;
    }
    if (argc == 3)
        quantum = strtoul(argv[2], NULL, 10);
    out = fopen(argv[1], "wb");
    if (!out) {
        perror(argv[1]);
        return 1;
    }
    pw_init(&argc, &argv);
    loop = pw_main_loop_new(NULL);
    signal(SIGINT, quit);
    signal(SIGTERM, quit);
    stream = pw_stream_new_simple(pw_main_loop_get_loop(loop), "virt-rx",
        pw_properties_new(PW_KEY_MEDIA_TYPE, "Audio", PW_KEY_MEDIA_CLASS, "Audio/Sink",
                          PW_KEY_NODE_NAME, "virt-rx", PW_KEY_NODE_DESCRIPTION, "virtual receiver",
                          PW_KEY_NODE_GROUP, "rx", NULL),
        &events, NULL);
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
    pw_stream_connect(stream, PW_DIRECTION_INPUT, PW_ID_ANY,
                      PW_STREAM_FLAG_MAP_BUFFERS | PW_STREAM_FLAG_RT_PROCESS, params, 1);
    pw_main_loop_run(loop);
    pw_stream_destroy(stream);
    pw_main_loop_destroy(loop);
    fclose(out);
    fprintf(stderr, "receiver: %llu bytes in %llu cycles, %llu without a buffer, %llu short\n",
            total, cycles, empty, short_cycles);
    pw_deinit();
    return 0;
}
