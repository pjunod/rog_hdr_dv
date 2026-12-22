// SPDX-License-Identifier: MIT
// Drives mpv's f_enhancement_pair.c, exactly as the mpv-fel-system-dv series
// builds it, through dual-layer frame sequences whose picture identity is
// known, and prints one JSON line per scenario.
//
// The filter is compiled against the minimal declarations in include/ and
// filters/. This file plays the rest of mpv:
// - the two pins feeding the filter, which it pulls up to its queue limit. As
//   in mpv, a frame wakes the filter only if the filter had asked for one, so a
//   filter that waits without asking stalls and never reaches EOF;
// - f_decoder_wrapper's correct_video_pts, which replaces a missing PTS with
//   the previous one plus 1/fps (25 fps fallback) before the filter sees it;
// - a video output that always wants the next frame.
// test_fel_pair_filter.py assembles the source, builds and checks this.
#include <stdarg.h>
#include <stdio.h>

#include "demux/au_id.h"
#include "f_enhancement_pair.c"

enum { PIN_BL, PIN_EL, PIN_OUT, PINS, FIFO = 128, LAYERS = 2 };

// Presentation slots last 40, 30 and 50 ms in turn, so a guessed timestamp
// (previous + 40 ms) drifts off the real ones.
static double slot_time(int picture) {
  static const int ms[] = {40, 30, 50};
  int t = 0;
  for (int i = 0; i < picture; i++)
    t += ms[i % 3];
  return t / 1000.0;
}

// One step of a scenario: a decoded base ('B') or enhancement ('E') frame
// arrives, or the player seeks ('S'). `stamp` is the picture whose time the
// frame carries; NONE means the packet had no timestamp.
enum { NONE = -1, OWN = -2 };
struct step {
  char kind;
  int picture;
  int stamp;
};

struct scenario {
  const char *name, *what;
  struct step steps[64];  // Ends at the first kind of 0.
  double fps;             // The stream's frame rate; 0 leaves mpv's 25 fps fallback.
  // Where a frame's identity comes from, made with mpv's own demux/au_id.h.
  // SPLIT: both layers in one track, marked with the packet's file position.
  // TRACKS: the container's timestamp, if any, and the disc clip.
  // UNKNOWN: a decoder that does not return it.
  enum { SPLIT, TRACKS, UNKNOWN } identity;
};

#define B(n) {'B', n, OWN}
#define B_AT(n, s) {'B', n, s}
#define B_UNTIMED(n) {'B', n, NONE}
#define E(n) {'E', n, OWN}
#define E_AT(n, s) {'E', n, s}
#define E_UNTIMED(n) {'E', n, NONE}
// The base picture n starts a new disc clip, whose stored timestamps start over.
#define CLIP(n) {'C', n, 0}
#define SEEK {'S', 0, 0}
// Frames between these arrive before the filter runs once.
#define BURST {'(', 0, 0}
#define WAKE {')', 0, 0}

static const struct scenario scenarios[] = {
    {"aligned", "both layers decode in step with their own timestamps",
     {B(0), E(0), B(1), E(1), B(2), E(2), B(3), E(3), B(4), E(4), B(5), E(5)},
     0, SPLIT},
    {"enhancement_late_within_queue",
     "the enhancement decoder is five pictures behind, inside the 8-frame queue",
     {B(0), B(1), B(2), B(3), B(4), E(0), B(5), E(1), B(6), E(2), B(7), E(3), E(4),
      E(5), E(6), E(7)},
     0, SPLIT},
    {"enhancement_late_beyond_queue",
     "the enhancement decoder is ten pictures behind, past the queue",
     {E(0), B(0), B(1), B(2), B(3), B(4), B(5), B(6), B(7), B(8), B(9), B(10), E(1),
      E(2), E(3), E(4), E(5), E(6), E(7), E(8), E(9), E(10)},
     0, SPLIT},
    {"enhancement_restarts_far_behind_base",
     "after a seek the enhancement decoder returns nine pictures from before the "
     "first base picture, and the base decoder then returns eight at once: both "
     "queues are full and every enhancement picture held is stale",
     {E(0), E(1), E(2), E(3), E(4), E(5), E(6), E(7), E(8), BURST, B(9), B(10),
      B(11), B(12), B(13), B(14), B(15), B(16), WAKE, E(9), E(10), E(11), E(12),
      E(13), E(14), E(15), E(16)},
     0, SPLIT},
    {"base_skips_to_seek_target",
     "the base decoder skips every second picture up to the seek target 8 and the "
     "enhancement decoder, still decoding all, is late (real titles, mpv 5.11)",
     {B(0), E(0), B(2), B(4), B(6), B(8), B(9), B(10), B(11), B(12), B(13), E(1),
      E(2), E(3), E(4), E(5), E(6), E(7), E(8), E(9), E(10), E(11), E(12), E(13)},
     0, SPLIT},
    {"equal_timestamps_on_different_pictures",
     "the enhancement layer's coded order differs, so its pictures 2 and 1 carry "
     "the access-unit timestamps of base pictures 1 and 2",
     {B(0), E(0), B(1), E_AT(2, 1), B(2), E_AT(1, 2), B(3), E(3), B(4), E(4)},
     0, SPLIT},
    {"enhancement_without_timestamps",
     "no enhancement frame has a timestamp; mpv guesses them at 25 fps",
     {B(0), E_UNTIMED(0), B(1), E_UNTIMED(1), B(2), E_UNTIMED(2), B(3), E_UNTIMED(3),
      B(4), E_UNTIMED(4), B(5), E_UNTIMED(5)},
     0, SPLIT},
    {"enhancement_without_timestamps_one_lost",
     "as above, and the enhancement decoder never outputs picture 1",
     {B(0), E_UNTIMED(0), B(1), B(2), E_UNTIMED(2), B(3), E_UNTIMED(3), B(4),
      E_UNTIMED(4), B(5), E_UNTIMED(5)},
     0, SPLIT},
    // The guessed timestamps follow the stream's frame rate, so the two
    // sequences above also run at a common film rate.
    {"enhancement_without_timestamps_23976",
     "no enhancement frame has a timestamp; mpv guesses them at 24000/1001 fps",
     {B(0), E_UNTIMED(0), B(1), E_UNTIMED(1), B(2), E_UNTIMED(2), B(3), E_UNTIMED(3),
      B(4), E_UNTIMED(4), B(5), E_UNTIMED(5)},
     24000.0 / 1001, SPLIT},
    {"enhancement_without_timestamps_one_lost_23976",
     "as above at 24000/1001 fps, and picture 1 is lost",
     {B(0), E_UNTIMED(0), B(1), B(2), E_UNTIMED(2), B(3), E_UNTIMED(3), B(4),
      E_UNTIMED(4), B(5), E_UNTIMED(5)},
     24000.0 / 1001, SPLIT},
    {"enhancement_picture_lost",
     "the enhancement decoder never outputs picture 2; timestamps are intact",
     {B(0), E(0), B(1), E(1), B(2), B(3), E(3), B(4), E(4)},
     0, SPLIT},
    {"enhancement_starts_later",
     "the stream starts on a base-only random access picture; the enhancement "
     "layer begins at picture 2",
     {B(0), B(1), B(2), E(2), B(3), E(3), B(4), E(4)},
     0, SPLIT},
    {"seek", "a seek resets both decoders and the filter mid-stream",
     {B(0), E(0), B(1), E(1), B(2), SEEK, B(20), E(20), B(21), E(21), B(22),
      E(22)},
     0, SPLIT},
    {"base_ends_first", "the final base picture has no enhancement picture",
     {B(0), E(0), B(1), E(1), B(2), E(2), B(3)},
     0, SPLIT},
    {"base_and_enhancement_interleave_in_bursts",
     "frame-threaded decoders return several pictures at once per layer",
     {B(0), B(1), B(2), B(3), E(0), E(1), E(2), E(3), B(4), B(5), B(6), B(7), E(4),
      E(5), E(6), E(7)},
     0, SPLIT},
    {"repeated_timestamp_and_enhancement_lost",
     "the file repeats a timestamp on pictures 1 and 2, and the enhancement "
     "decoder never outputs picture 1",
     {B(0), E(0), B(1), B_AT(2, 1), E_AT(2, 1), B(3), E(3), B(4), E(4)},
     0, SPLIT},
    {"base_picture_lost", "the base decoder never outputs picture 2",
     {B(0), E(0), B(1), E(1), E(2), B(3), E(3), B(4), E(4)},
     0, SPLIT},
    {"enhancement_disjoint_from_base",
     "both queues fill with pictures that have no partner, the base first",
     {B(0), B(1), B(2), B(3), B(4), B(5), B(6), B(7), E(20), E(21), E(22), E(23),
      E(24), E(25), E(26), E(27), B(20), B(21)},
     0, SPLIT},
    {"two_tracks", "each layer has its own track; one enhancement picture is lost",
     {B(0), E(0), B(1), E(1), B(2), B(3), E(3), B(4), E(4)},
     0, TRACKS},
    {"two_tracks_enhancement_without_timestamps",
     "as above, and the enhancement track has no timestamps: nothing identifies "
     "its pictures",
     {B(0), E_UNTIMED(0), B(1), E_UNTIMED(1), B(2), E_UNTIMED(2)},
     0, TRACKS},
    {"two_tracks_base_without_timestamps",
     "as above, but the base track has none",
     {B_UNTIMED(0), E(0), B_UNTIMED(1), E(1), B_UNTIMED(2), E(2)},
     0, TRACKS},
    {"two_tracks_one_enhancement_timestamp_missing",
     "one enhancement picture has no timestamp; the rest still pair",
     {E_UNTIMED(0), B(0), B(1), E(1), B(2), E(2), B(3), E(3)},
     0, TRACKS},
    {"disc_clip_reuses_timestamps",
     "a clip without its enhancement layer, then one whose stored timestamps are "
     "the same",
     {B(0), B(1), B(2), B(3), B(4), B(5), CLIP(6), B(6), E(6), B(7), E(7), B(8), E(8),
      B(9), E(9), B(10), E(10), B(11), E(11)},
     0, TRACKS},
    {"decoders_return_no_identity",
     "neither decoder returns the identity, and one enhancement picture is lost",
     {B(0), E(0), B(1), B(2), E(2), B(3), E(3)},
     0, UNKNOWN},
    {"two_tracks_long_enhancement_without_timestamps",
     "more unidentified enhancement pictures than the queue holds",
     {B(0), E_UNTIMED(0), B(1), E_UNTIMED(1), B(2), E_UNTIMED(2), B(3), E_UNTIMED(3),
      B(4), E_UNTIMED(4), B(5), E_UNTIMED(5), B(6), E_UNTIMED(6), B(7), E_UNTIMED(7),
      B(8), E_UNTIMED(8), B(9), E_UNTIMED(9), B(10), E_UNTIMED(10)},
     0, TRACKS},
    {"two_tracks_unidentified_pictures_in_both_layers",
     "an enhancement and a later base picture have no timestamp, and must not "
     "match each other",
     {E_UNTIMED(0), B(1), B_UNTIMED(2), E(1), E(2), B(3), E(3)},
     0, TRACKS},
    {"two_tracks_queue_full_behind_unidentified_enhancement",
     "one unidentified and seven orphaned enhancement pictures fill the queue",
     {E_UNTIMED(0), E(1), E(2), E(3), E(4), E(5), E(6), E(7), B(8), E(8), B(9), E(9)},
     0, TRACKS},
    {"enhancement_ends_on_orphan",
     "the last enhancement picture held has no base picture when the stream ends",
     {B(0), E(0), B(1), B(2), E(9)},
     0, SPLIT},
    {"orphan_enhancement_with_late_timestamp",
     "an orphan with a wrong timestamp waits at the head while the enhancement "
     "decoder is slow",
     {E_AT(40, 30), B(0), B(1), B(2), B(3), B(4), B(5), B(6), B(7), E(0), E(1), E(2),
      E(3), E(4), E(5), E(6), E(7)},
     0, SPLIT},
    {"both_heads_without_partner",
     "the enhancement of picture 0 and the base of picture 1 are lost; the next "
     "pair shows it at once",
     {B(0), E(1), B(2), E(2), B(3), E(3), B(4), E(4), B(5), E(5)},
     0, SPLIT},
};
enum { SCENARIOS = sizeof(scenarios) / sizeof(scenarios[0]) };

struct mp_pin {
  struct mp_frame q[FIFO];
  size_t head, count;
  bool wants;
  bool requested;  // The filter found the pin empty and waits for a frame.
};

static struct {
  struct mp_filter f;
  struct mp_pin pin[PINS];
  struct mp_pin *ppins[2];
  double last_pts[LAYERS], first_pts[LAYERS], fps;
  unsigned epoch;
  int clip, clip_start;
  int last_out;             // Picture of the last base frame output, or -1.
  unsigned base_in, base_reset, out_of_order, peak_layer[LAYERS];
  bool eof, failed;
  unsigned exact, wrong, base_only, dropped_enhancement, peak_held, guessed;
  unsigned alone_eof, alone_newer, alone_unidentified, rpu_errors, unreported;
} run;

static long live_images;
static int rpu_payload[64];

void *harness_grow(void *p, size_t size, size_t count) {
  void *q = realloc(p, size * count);
  if (!q)
    abort();
  return q;
}

AVBufferRef *av_buffer_ref(const AVBufferRef *buf) {
  AVBufferRef *ref = malloc(sizeof(*ref));
  if (!ref)
    abort();
  *ref = *buf;
  return ref;
}

void av_buffer_unref(AVBufferRef **buf) {
  free(*buf);
  *buf = NULL;
}

static void image_free(struct mp_image *img) {
  if (!img)
    return;
  for (int i = 0; i < img->num_ff_side_data; i++)
    av_buffer_unref(&img->ff_side_data[i].buf);
  free(img->ff_side_data);
  av_buffer_unref(&img->dovi);
  image_free(img->enhancement_layer);
  free(img);
  live_images--;
}

// Only images reach talloc_free: the filter is never made through
// mp_enhancement_pair_create here.
void talloc_free(void *ptr) { image_free(ptr); }

void harness_log(const char *level, const char *fmt, ...) {
  char line[256];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(line, sizeof(line), fmt, ap);
  va_end(ap);
  if (getenv("FEL_PAIR_FILTER_LOG"))
    fprintf(stderr, "[%s] %s", level, line);
  if (strstr(line, "dropping stale EL"))
    run.dropped_enhancement++;
  else if (strstr(line, "(el_eof"))
    run.alone_eof++;
  else if (strstr(line, "(el_newer"))
    run.alone_newer++;
  else if (strstr(line, "(no_identity"))
    run.alone_unidentified++;
}

bool mp_pin_out_request_data(struct mp_pin *p) {
  p->requested = !p->count;
  return p->count > 0;
}

struct mp_frame mp_pin_out_read(struct mp_pin *p) {
  if (!p->count)
    return (struct mp_frame){0};
  struct mp_frame frame = p->q[p->head];
  p->head = (p->head + 1) % FIFO;
  p->count--;
  return frame;
}

// Returns whether the filter was waiting for this frame.
static bool pin_push(struct mp_pin *p, struct mp_frame frame) {
  if (p->count == FIFO)
    abort();
  bool requested = p->requested;
  p->requested = false;
  p->q[(p->head + p->count++) % FIFO] = frame;
  return requested;
}

void mp_frame_unref(struct mp_frame *frame) {
  if (frame->type == MP_FRAME_VIDEO)
    image_free(frame->data);
  *frame = (struct mp_frame){0};
}

bool mp_pin_in_needs_data(struct mp_pin *p) { return p->wants; }

// The video output scores what the filter releases.
void mp_pin_in_write(struct mp_pin *p, struct mp_frame frame) {
  p->wants = false;
  if (frame.type == MP_FRAME_EOF) {
    run.eof = true;
    return;
  }
  struct mp_image *bl = frame.data;
  struct mp_image *el = bl->enhancement_layer;
  // Base pictures leave once each, in presentation order within a seek epoch.
  if (bl->epoch != run.epoch || bl->picture <= run.last_out)
    run.out_of_order++;
  run.last_out = bl->picture;
  if (!!el == !!bl->enhancement_missing)
    run.unreported++;  // Every base-only picture says so, and no pair does.
  if (!el) {
    run.base_only++;
  } else {
    int rpus = 0;
    for (int i = 0; i < bl->num_ff_side_data; i++)
      if (bl->ff_side_data[i].type == AV_FRAME_DATA_DOVI_RPU_BUFFER &&
          *(int *)bl->ff_side_data[i].buf->data == el->picture)
        rpus++;
    // The reconstruction state and raw RPU must both come from the
    // enhancement picture the base picture was composed with.
    if (rpus != 1 || bl->num_ff_side_data != 1 || !bl->dovi ||
        *(int *)bl->dovi->data != el->picture)
      run.rpu_errors++;
    if (bl->picture == el->picture && bl->epoch == run.epoch && el->epoch == run.epoch)
      run.exact++;
    else
      run.wrong++;
  }
  image_free(bl);
}

void mp_pin_set_manual_connection_for(struct mp_pin *p, struct mp_filter *f) {
  (void)p;
  (void)f;
}
struct mp_filter *mp_filter_create(struct mp_filter *parent,
                                   const struct mp_filter_info *info) {
  (void)parent;
  (void)info;
  return NULL;
}
struct mp_pin *mp_filter_add_pin(struct mp_filter *f, enum mp_pin_dir dir,
                                 const char *name) {
  (void)f;
  (void)dir;
  (void)name;
  return NULL;
}
void mp_filter_internal_mark_failed(struct mp_filter *f) {
  (void)f;
  run.failed = true;
}
struct mp_decoder_wrapper *mp_decoder_wrapper_create(struct mp_filter *parent,
                                                     struct sh_stream *src) {
  (void)parent;
  (void)src;
  return NULL;
}
void mp_decoder_wrapper_set_extra_hw_frames(struct mp_decoder_wrapper *d, int num) {
  (void)d;
  (void)num;
}
bool mp_decoder_wrapper_reinit(struct mp_decoder_wrapper *d) {
  (void)d;
  return false;
}

static void clear_pins(void) {
  for (int i = 0; i < PINS; i++) {
    while (run.pin[i].count) {
      struct mp_frame frame = mp_pin_out_read(&run.pin[i]);
      mp_frame_unref(&frame);
    }
  }
}

// mpv runs the filter whenever a pin changes, and the output keeps pulling.
static void pump(void) {
  for (int guard = 0; guard < 4 * FIFO && !run.failed && !run.eof; guard++) {
    run.pin[PIN_OUT].wants = true;
    pair_process(&run.f);
    struct priv *p = run.f.priv;
    unsigned held = (unsigned)(p->num_bl_pending + p->num_el_pending);
    if (held > run.peak_held)
      run.peak_held = held;
    if ((unsigned)p->num_bl_pending > run.peak_layer[0])
      run.peak_layer[0] = (unsigned)p->num_bl_pending;
    if ((unsigned)p->num_el_pending > run.peak_layer[1])
      run.peak_layer[1] = (unsigned)p->num_el_pending;
    if (run.pin[PIN_OUT].wants)
      return;
  }
}

static void reset_timestamps(void) {
  for (int l = 0; l < LAYERS; l++)
    run.last_pts[l] = run.first_pts[l] = MP_NOPTS_VALUE;
}

static bool deliver(const struct scenario *sc, const struct step *s) {
  int layer = s->kind == 'E';
  int stamp = s->stamp == OWN ? s->picture : s->stamp;
  double pts = stamp == NONE ? MP_NOPTS_VALUE : slot_time(stamp);
  // f_decoder_wrapper records the first packet timestamp after a reset ...
  if (run.first_pts[layer] == MP_NOPTS_VALUE)
    run.first_pts[layer] = pts;
  // ... and correct_video_pts makes one up when a frame has none.
  if (pts == MP_NOPTS_VALUE) {
    run.guessed++;
    double base = run.first_pts[layer];
    pts = run.last_pts[layer] == MP_NOPTS_VALUE ? (base == MP_NOPTS_VALUE ? 0 : base)
                                                : run.last_pts[layer] + 1.0 / run.fps;
  }
  run.last_pts[layer] = pts;
  struct mp_image *img = calloc(1, sizeof(*img));
  if (!img)
    abort();
  live_images++;
  img->pts = pts;
  img->picture = s->picture;
  if (sc->identity == SPLIT)
    img->au_id = au_id_from_position(100000 * (int64_t)s->picture, 0);
  else if (sc->identity == TRACKS && stamp != NONE)
    img->au_id = au_id_in_segment(
        au_id_from_time((int64_t)(1e6 * slot_time(stamp - run.clip_start) + 0.5)), run.clip);
  img->epoch = run.epoch;
  if (!layer)
    run.base_in++;
  if (layer) {
    AVBufferRef rpu = {(uint8_t *)&rpu_payload[s->picture & 63], sizeof(int)};
    img->dovi = av_buffer_ref(&rpu);
    img->ff_side_data = harness_grow(NULL, sizeof(*img->ff_side_data), 1);
    img->ff_side_data[0] = (struct mp_ff_side_data){AV_FRAME_DATA_DOVI_RPU_BUFFER,
                                                    av_buffer_ref(&rpu)};
    img->num_ff_side_data = 1;
  }
  return pin_push(&run.pin[layer ? PIN_EL : PIN_BL], MAKE_FRAME(MP_FRAME_VIDEO, img));
}

static void finish(void) {
  if (!run.f.priv)
    return;
  pair_destroy(&run.f);
  struct priv *p = run.f.priv;
  free(p->bl_pending);
  free(p->el_pending);
  free(run.f.priv);
  clear_pins();
}

static void play(const struct scenario *sc) {
  memset(&run, 0, sizeof(run));
  run.f.priv = calloc(1, pair_filter.priv_size);
  if (!run.f.priv)
    abort();
  run.ppins[0] = &run.pin[PIN_BL];
  run.ppins[1] = &run.pin[PIN_OUT];
  run.f.ppins = run.ppins;
  ((struct priv *)run.f.priv)->el_in = &run.pin[PIN_EL];
  reset_timestamps();
  run.fps = sc->fps > 0 ? sc->fps : 25;
  run.last_out = -1;
  pump();  // The video output asks for its first frame.
  bool burst = false, wake = false;
  for (const struct step *s = sc->steps; s->kind && !run.failed; s++) {
    if (s->kind == 'S') {
      // A seek resets every filter and decoder wrapper; frames in transit go.
      run.base_reset += (unsigned)((struct priv *)run.f.priv)->num_bl_pending;
      for (size_t i = 0; i < run.pin[PIN_BL].count; i++)
        run.base_reset++;
      run.last_out = -1;
      clear_pins();
      pair_reset(&run.f);
      reset_timestamps();
      run.epoch++;
      pump();
      continue;
    }
    if (s->kind == 'C') {
      run.clip++;
      run.clip_start = s->picture;
      continue;
    }
    if (s->kind == '(' || s->kind == ')')
      burst = s->kind == '(';
    else
      wake |= deliver(sc, s);
    if (wake && !burst) {
      wake = false;
      pump();
    }
  }
  bool requested = pin_push(&run.pin[PIN_BL], MP_EOF_FRAME);
  if (pin_push(&run.pin[PIN_EL], MP_EOF_FRAME) || requested)
    pump();
}

int main(void) {
  for (int i = 0; i < 64; i++)
    rpu_payload[i] = i;
  for (size_t i = 0; i < SCENARIOS; i++) {
    play(&scenarios[i]);
    printf("{\"scenario\":\"%s\",\"exact_pairs\":%u,\"wrong_pairs\":%u,"
           "\"base_only\":%u,\"dropped_enhancement\":%u,\"guessed_timestamps\":%u,"
           "\"alone_after_enhancement_eof\":%u,\"alone_before_newer_enhancement\":%u,"
           "\"alone_without_identity\":%u,\"peak_held\":%u,\"peak_base_queue\":%u,"
           "\"peak_enhancement_queue\":%u,\"base_in\":%u,\"base_reset\":%u,"
           "\"out_of_order\":%u,\"eof\":%s,\"failed\":%s,\"rpu_errors\":%u,"
           "\"unreported\":%u}\n",
           scenarios[i].name, run.exact, run.wrong, run.base_only,
           run.dropped_enhancement, run.guessed, run.alone_eof, run.alone_newer,
           run.alone_unidentified, run.peak_held, run.peak_layer[0], run.peak_layer[1],
           run.base_in, run.base_reset, run.out_of_order, run.eof ? "true" : "false",
           run.failed ? "true" : "false", run.rpu_errors, run.unreported);
    finish();
  }
  printf("{\"leaked_images\":%ld}\n", live_images);
  return 0;
}
