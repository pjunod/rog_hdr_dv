#pragma once
#include <stdbool.h>
#include <libavutil/buffer.h>
struct mp_ff_side_data { int type; AVBufferRef *buf; };
struct mp_image_params {
  bool no_dovi, no_enhancement_layer;
  struct { void *dovi; int sys; } repr;
  struct {
    int primaries, transfer;
    struct { float min_luma, max_luma, max_pq_y, avg_pq_y; } hdr;
  } color;
};
struct mp_image {
  double pts;
  struct mp_image_params params;
  AVBufferRef *dovi;
  struct mp_ff_side_data *ff_side_data;
  int num_ff_side_data;
  struct mp_image *enhancement_layer;
  int picture;     // Test only: which picture this frame really is.
  unsigned epoch;  // Test only: increments at each seek.
};
