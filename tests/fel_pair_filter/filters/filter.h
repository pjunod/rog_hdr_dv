#pragma once
#include <stdbool.h>
#include <stddef.h>
enum mp_frame_type { MP_FRAME_NONE, MP_FRAME_VIDEO, MP_FRAME_EOF };
struct mp_frame { enum mp_frame_type type; void *data; };
#define MAKE_FRAME(t, d) ((struct mp_frame){(t), (d)})
#define MP_EOF_FRAME ((struct mp_frame){MP_FRAME_EOF, NULL})
enum mp_pin_dir { MP_PIN_IN, MP_PIN_OUT };
struct mp_pin;
struct mp_filter;
bool mp_pin_out_request_data(struct mp_pin *p);
struct mp_frame mp_pin_out_read(struct mp_pin *p);
bool mp_pin_in_needs_data(struct mp_pin *p);
void mp_pin_in_write(struct mp_pin *p, struct mp_frame frame);
void mp_frame_unref(struct mp_frame *frame);
void mp_pin_set_manual_connection_for(struct mp_pin *p, struct mp_filter *f);
