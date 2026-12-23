// hls::stream for C simulation with a plain C++ compiler. Vitis HLS ships its own hls_stream.h; this file is
// on the include path only when the kernels are built without Vitis (hls/Makefile, the tests). It offers the
// calls the two IP top levels use: write, read, read_nb, empty, size.
#pragma once
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <deque>

namespace hls {

template <typename T>
class stream {
public:
    stream() {}
    explicit stream(const char*) {}
    void write(const T& v) { q_.push_back(v); }
    T read() {
        if (q_.empty()) { std::fprintf(stderr, "hls::stream: read from an empty stream\n"); std::abort(); }
        T v = q_.front();
        q_.pop_front();
        return v;
    }
    bool read_nb(T& v) {
        if (q_.empty()) return false;
        v = q_.front();
        q_.pop_front();
        return true;
    }
    bool empty() const { return q_.empty(); }
    std::size_t size() const { return q_.size(); }

private:
    std::deque<T> q_;
};

}  // namespace hls
