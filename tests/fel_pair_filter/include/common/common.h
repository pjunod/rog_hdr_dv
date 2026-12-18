#pragma once
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#define MP_NOPTS_VALUE (-0x1p+63)
#define MP_TARRAY_APPEND(ctx, p, idx, ...)                          \
  do {                                                              \
    (void)(ctx);                                                    \
    (p) = harness_grow((p), sizeof(*(p)), (size_t)(idx) + 1);       \
    (p)[(idx)] = (__VA_ARGS__);                                     \
    (idx)++;                                                        \
  } while (0)
#define MP_TARRAY_REMOVE_AT(p, idx, at)                             \
  do {                                                              \
    memmove(&(p)[(at)], &(p)[(at) + 1],                             \
            ((size_t)(idx) - (size_t)(at) - 1) * sizeof((p)[0]));   \
    (idx)--;                                                        \
  } while (0)
void *harness_grow(void *p, size_t size, size_t count);
void talloc_free(void *ptr);
