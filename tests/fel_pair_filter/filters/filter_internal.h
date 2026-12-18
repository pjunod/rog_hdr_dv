#pragma once
#include "filter.h"
struct mp_filter_info {
  const char *name;
  size_t priv_size;
  void (*process)(struct mp_filter *f);
  void (*reset)(struct mp_filter *f);
  void (*destroy)(struct mp_filter *f);
};
struct mp_filter {
  void *priv;
  struct mp_pin **ppins;
  struct mp_pin **pins;
};
struct mp_filter *mp_filter_create(struct mp_filter *parent, const struct mp_filter_info *info);
struct mp_pin *mp_filter_add_pin(struct mp_filter *f, enum mp_pin_dir dir, const char *name);
void mp_filter_internal_mark_failed(struct mp_filter *f);
