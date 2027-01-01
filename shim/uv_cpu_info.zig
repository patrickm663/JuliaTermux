// Opt-in glibc LD_PRELOAD shim for Android Termux.
// Julia resolves uv_cpu_info directly inside libjulia-internal.so, which calls
// uv__open_file("/proc/stat") -> open@plt. Intercepting only EACCES on
// read-only opens of "/proc/stat" and returning a pipe pre-filled with
// zero-counter cpu lines lets libuv run its own /proc/cpuinfo and cpufreq
// parsing and uv_free_cpu_info cleanup with zero struct-ABI coupling.

const std = @import("std");

const EACCES: c_int = 13;
const O_ACCMODE: c_int = 3;
const O_RDONLY: c_int = 0;
const O_CLOEXEC: c_int = 0o2000000;
const SC_NPROCESSORS_ONLN: c_int = 84;
const MAX_CPUS: usize = 256;
const RTLD_NEXT: ?*anyopaque = @ptrFromInt(std.math.maxInt(usize));

const OpenFn = *const fn ([*:0]const u8, c_int, c_uint) callconv(.c) c_int;

extern "c" fn dlsym(handle: ?*anyopaque, symbol: [*:0]const u8) ?*anyopaque;
extern "c" fn __errno_location() *c_int;
extern "c" fn sysconf(name: c_int) c_long;
extern "c" fn pipe2(fds: *[2]c_int, flags: c_int) c_int;
extern "c" fn write(fd: c_int, buf: [*]const u8, count: usize) isize;
extern "c" fn close(fd: c_int) c_int;

var real_open_addr: usize = 0;
var real_open64_addr: usize = 0;

fn getRealOpen(cache: *usize, name: [*:0]const u8) ?OpenFn {
    const cached = @atomicLoad(usize, cache, .acquire);
    if (cached != 0) return @ptrFromInt(cached);
    const sym = dlsym(RTLD_NEXT, name) orelse return null;
    const addr = @intFromPtr(sym);
    @atomicStore(usize, cache, addr, .release);
    return @ptrFromInt(addr);
}

fn writeAll(fd: c_int, data: []const u8) bool {
    var written: usize = 0;
    while (written < data.len) {
        const n = write(fd, data.ptr + written, data.len - written);
        if (n <= 0) return false;
        written += @intCast(n);
    }
    return true;
}

fn makeSyntheticProcStatFd() c_int {
    const raw_online = sysconf(SC_NPROCESSORS_ONLN);
    var n: usize = if (raw_online > 0) @intCast(raw_online) else 1;
    if (n > MAX_CPUS) n = MAX_CPUS;

    var buf: [8192]u8 = undefined;
    var pos: usize = 0;
    const header = "cpu  0 0 0 0 0 0 0 0 0 0\n";
    @memcpy(buf[pos .. pos + header.len], header);
    pos += header.len;

    var i: usize = 0;
    while (i < n) : (i += 1) {
        const line = std.fmt.bufPrint(buf[pos..], "cpu{d} 0 0 0 0 0 0 0 0 0 0\n", .{i}) catch break;
        pos += line.len;
    }

    var fds: [2]c_int = .{ -1, -1 };
    if (pipe2(&fds, O_CLOEXEC) != 0) return -1;
    if (!writeAll(fds[1], buf[0..pos])) {
        _ = close(fds[0]);
        _ = close(fds[1]);
        return -1;
    }
    _ = close(fds[1]);
    return fds[0];
}

fn interceptOpen(cache: *usize, name: [*:0]const u8, path: [*:0]const u8, flags: c_int, mode: c_uint) c_int {
    const real_fn = getRealOpen(cache, name) orelse {
        __errno_location().* = EACCES;
        return -1;
    };
    const fd = real_fn(path, flags, mode);
    if (fd >= 0) return fd;

    const saved_errno = __errno_location().*;
    if (saved_errno == EACCES and (flags & O_ACCMODE) == O_RDONLY) {
        if (std.mem.eql(u8, std.mem.span(path), "/proc/stat")) {
            const syn = makeSyntheticProcStatFd();
            if (syn >= 0) {
                __errno_location().* = 0;
                return syn;
            }
        }
    }
    __errno_location().* = saved_errno;
    return -1;
}

export fn open(path: [*:0]const u8, flags: c_int, mode: c_uint) callconv(.c) c_int {
    return interceptOpen(&real_open_addr, "open", path, flags, mode);
}

export fn open64(path: [*:0]const u8, flags: c_int, mode: c_uint) callconv(.c) c_int {
    return interceptOpen(&real_open64_addr, "open64", path, flags, mode);
}
