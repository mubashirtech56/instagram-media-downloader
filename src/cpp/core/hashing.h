#pragma once

#include <cstdint>
#include <string>

namespace igdown::hash {

/**
 * xxHash64 (reference algorithm, public domain) computed over a contiguous
 * memory buffer.
 */
uint64_t xxh64(const void* data, size_t len, uint64_t seed);

/** Hash a file in streaming chunks. Returns empty string on I/O error. */
std::string hash_file_xxh64(const std::string& path);

/** Hash a byte vector in memory; returns hex string. */
std::string hash_bytes(const std::string& data);

}  // namespace igdown::hash