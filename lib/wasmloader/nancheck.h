#ifndef WASMLOADER_NANCHECK_H
#define WASMLOADER_NANCHECK_H

#include <stddef.h>

int wl_nan_check(const unsigned char* wasm, size_t size, char* words, size_t words_size);

#endif
