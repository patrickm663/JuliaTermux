// Lightweight glibc arena fragmentation & RSS telemetry micro-library for Julia
// on Termux (aarch64-linux-gnu.2.33+). Reads mallinfo2() and /proc/self/statm
// so warm MCP sessions can skip redundant GC.gc(true) pauses when memory is
// genuinely live rather than trapped in fragmented glibc arenas.

const std = @import("std");

const SC_PAGESIZE: c_int = 30;
const O_RDONLY: c_int = 0;

// Verified 80-byte glibc mallinfo2 layout on aarch64-linux-gnu.
const MallInfo2 = extern struct {
    arena: usize,
    ordblks: usize,
    smblks: usize,
    hblks: usize,
    hblkhd: usize,
    usmblks: usize,
    fsmblks: usize,
    uordblks: usize,
    fordblks: usize,
    keepcost: usize,
};

extern "c" fn mallinfo2() callconv(.c) MallInfo2;
extern "c" fn malloc_trim(pad: usize) callconv(.c) c_int;
extern "c" fn sysconf(name: c_int) c_long;
extern "c" fn open(path: [*:0]const u8, flags: c_int, ...) c_int;
extern "c" fn read(fd: c_int, buf: [*]u8, count: usize) isize;
extern "c" fn close(fd: c_int) c_int;

fn readStatmRssKib() i64 {
    const fd = open("/proc/self/statm", O_RDONLY);
    if (fd < 0) return -1;
    defer _ = close(fd);

    var buf: [128]u8 = undefined;
    const n_raw = read(fd, &buf, buf.len);
    if (n_raw <= 0) return -1;
    const text = buf[0..@intCast(n_raw)];

    // statm format: "<size_pages> <resident_pages> ..."
    var pos: usize = 0;
    while (pos < text.len and text[pos] != ' ') : (pos += 1) {}
    while (pos < text.len and text[pos] == ' ') : (pos += 1) {}
    var end = pos;
    while (end < text.len and text[end] >= '0' and text[end] <= '9') : (end += 1) {}
    if (end == pos) return -1;

    const pages = std.fmt.parseInt(i64, text[pos..end], 10) catch return -1;
    const raw_ps = sysconf(SC_PAGESIZE);
    const page_bytes: i64 = if (raw_ps > 0) @intCast(raw_ps) else 4096;
    return @divTrunc(pages * page_bytes, 1024);
}

export fn termux_mem_stats(
    out_rss_kib: *i64,
    out_arena: *u64,
    out_uordblks: *u64,
    out_fordblks: *u64,
    out_keepcost: *u64,
) callconv(.c) i32 {
    const mi = mallinfo2();
    out_rss_kib.* = readStatmRssKib();
    out_arena.* = @intCast(mi.arena);
    out_uordblks.* = @intCast(mi.uordblks);
    out_fordblks.* = @intCast(mi.fordblks);
    out_keepcost.* = @intCast(mi.keepcost);
    return 0;
}

// Trims glibc arenas only when fordblks >= min_fordblks_bytes.
// Returns 1 if malloc_trim(0) was invoked, 0 if skipped.
export fn termux_trim_if_fragmented(
    min_fordblks_bytes: u64,
    out_before: *u64,
    out_after: *u64,
) callconv(.c) i32 {
    const before: u64 = @intCast(mallinfo2().fordblks);
    out_before.* = before;
    if (before < min_fordblks_bytes) {
        out_after.* = before;
        return 0;
    }
    _ = malloc_trim(0);
    const after: u64 = @intCast(mallinfo2().fordblks);
    out_after.* = after;
    return 1;
}
