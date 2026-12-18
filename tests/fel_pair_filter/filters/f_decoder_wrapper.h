#pragma once
#include <stdbool.h>
struct mp_filter;
struct sh_stream;
struct mp_decoder_wrapper { struct mp_filter *f; };
struct mp_decoder_wrapper *mp_decoder_wrapper_create(struct mp_filter *parent, struct sh_stream *src);
void mp_decoder_wrapper_set_extra_hw_frames(struct mp_decoder_wrapper *d, int num);
bool mp_decoder_wrapper_reinit(struct mp_decoder_wrapper *d);
