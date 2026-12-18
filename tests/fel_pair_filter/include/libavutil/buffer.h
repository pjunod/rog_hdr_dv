#pragma once
#include <stdint.h>
typedef struct AVBufferRef { uint8_t *data; int size; } AVBufferRef;
AVBufferRef *av_buffer_ref(const AVBufferRef *buf);
void av_buffer_unref(AVBufferRef **buf);
