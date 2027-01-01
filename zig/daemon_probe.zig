// Tiny static Unix-socket probe for the shared Julia MCP daemon and /proc/meminfo.
// Compiles statically against musl on Termux (~65 KiB, ~3 ms cold start) with zero
// external dependencies and zero patchelf required.

const std = @import("std");

const AF_UNIX: c_int = 1;
const SOCK_STREAM: c_int = 1;
const SOL_SOCKET: c_int = 1;
const SO_RCVTIMEO: c_int = 20;
const SO_SNDTIMEO: c_int = 21;

const SockAddrUn = extern struct {
    sun_family: u16,
    sun_path: [108]u8,
};

const TimeVal = extern struct {
    tv_sec: i64,
    tv_usec: i64,
};

const DIR = opaque {};
const Dirent = extern struct {
    d_ino: u64,
    d_off: i64,
    d_reclen: u16,
    d_type: u8,
    d_name: [256]u8,
};

const FILE = opaque {};
extern "c" fn socket(domain: c_int, sock_type: c_int, protocol: c_int) c_int;
extern "c" fn connect(fd: c_int, addr: *const SockAddrUn, addrlen: u32) c_int;
extern "c" fn setsockopt(fd: c_int, level: c_int, optname: c_int, optval: *const anyopaque, optlen: u32) c_int;
extern "c" fn send(fd: c_int, buf: [*]const u8, len: usize, flags: c_int) isize;
extern "c" fn recv(fd: c_int, buf: [*]u8, len: usize, flags: c_int) isize;
extern "c" fn close(fd: c_int) c_int;
extern "c" fn opendir(name: [*:0]const u8) ?*DIR;
extern "c" fn readdir(dirp: *DIR) ?*Dirent;
extern "c" fn closedir(dirp: *DIR) c_int;
extern "c" fn fopen(path: [*:0]const u8, mode: [*:0]const u8) ?*FILE;
extern "c" fn fread(ptr: [*]u8, size: usize, nmemb: usize, stream: *FILE) usize;
extern "c" fn fclose(stream: *FILE) c_int;
extern "c" fn getenv(name: [*:0]const u8) ?[*:0]const u8;
extern "c" fn write(fd: c_int, buf: [*]const u8, n: usize) isize;

fn writeAll(fd: c_int, data: []const u8) void {
    var off: usize = 0;
    while (off < data.len) {
        const n = write(fd, data.ptr + off, data.len - off);
        if (n <= 0) return;
        off += @intCast(n);
    }
}

fn parseFloatPrefix(s: []const u8) f64 {
    var end: usize = 0;
    while (end < s.len) : (end += 1) {
        const ch = s[end];
        if ((ch >= '0' and ch <= '9') or ch == '.' or ch == '-' or ch == '+' or ch == 'e' or ch == 'E') {
            continue;
        }
        break;
    }
    if (end == 0) return 0.0;
    return std.fmt.parseFloat(f64, s[0..end]) catch 0.0;
}

fn skipWs(s: []const u8, idx: usize) usize {
    var i = idx;
    while (i < s.len and (s[i] == ' ' or s[i] == '\t' or s[i] == '\r' or s[i] == '\n')) : (i += 1) {}
    return i;
}

fn envBasename(path: []const u8) []const u8 {
    var trimmed = path;
    while (trimmed.len > 1 and trimmed[trimmed.len - 1] == '/') {
        trimmed = trimmed[0 .. trimmed.len - 1];
    }
    if (trimmed.len == 0) return "temp";
    if (std.mem.lastIndexOfScalar(u8, trimmed, '/')) |slash| {
        const base = trimmed[slash + 1 ..];
        return if (base.len > 0) base else "temp";
    }
    return trimmed;
}

const ProbeState = struct {
    alive_daemons: usize = 0,
    session_count: usize = 0,
    total_rss_mib: f64 = 0.0,
    names_buf: [3][64]u8 = undefined,
    names_len: [3]usize = @splat(0),
    names_stored: usize = 0,

    fn addSession(self: *ProbeState, env_path: []const u8, rss_mib: f64) void {
        self.session_count += 1;
        self.total_rss_mib += rss_mib;
        if (self.names_stored < 3) {
            const base = envBasename(env_path);
            const n = @min(base.len, 64);
            @memcpy(self.names_buf[self.names_stored][0..n], base[0..n]);
            self.names_len[self.names_stored] = n;
            self.names_stored += 1;
        }
    }
};

fn parseDaemonResponse(raw: []const u8, state: *ProbeState) void {
    // Check "ok": true
    const ok_key = std.mem.indexOf(u8, raw, "\"ok\"") orelse return;
    const colon = std.mem.indexOfScalarPos(u8, raw, ok_key + 4, ':') orelse return;
    const vpos = skipWs(raw, colon + 1);
    if (!std.mem.startsWith(u8, raw[vpos..], "true")) return;

    state.alive_daemons += 1;

    const sess_key = std.mem.indexOf(u8, raw, "\"sessions\"") orelse return;
    const arr_start = std.mem.indexOfScalarPos(u8, raw, sess_key + 10, '[') orelse return;
    var pos = arr_start + 1;
    while (pos < raw.len) {
        pos = skipWs(raw, pos);
        if (pos >= raw.len or raw[pos] == ']') break;
        if (raw[pos] != '{') {
            pos += 1;
            continue;
        }
        const obj_end = std.mem.indexOfScalarPos(u8, raw, pos + 1, '}') orelse break;
        const obj = raw[pos .. obj_end + 1];

        var env_path: []const u8 = "";
        if (std.mem.indexOf(u8, obj, "\"env_path\"")) |ek| {
            if (std.mem.indexOfScalarPos(u8, obj, ek + 10, ':')) |ec| {
                const ev = skipWs(obj, ec + 1);
                if (ev < obj.len and obj[ev] == '"') {
                    if (std.mem.indexOfScalarPos(u8, obj, ev + 1, '"')) |eq| {
                        env_path = obj[ev + 1 .. eq];
                    }
                }
            }
        }

        var rss: f64 = 0.0;
        if (std.mem.indexOf(u8, obj, "\"rss_mib\"")) |rk| {
            if (std.mem.indexOfScalarPos(u8, obj, rk + 9, ':')) |rc| {
                const rv = skipWs(obj, rc + 1);
                rss = parseFloatPrefix(obj[rv..]);
            }
        }

        state.addSession(env_path, rss);
        pos = obj_end + 1;
    }
}

fn querySocket(sock_path: []const u8, state: *ProbeState) void {
    if (sock_path.len >= 108) return;
    const fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) return;
    defer _ = close(fd);

    const tv = TimeVal{ .tv_sec = 0, .tv_usec = 300_000 };
    _ = setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, @sizeOf(TimeVal));
    _ = setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, @sizeOf(TimeVal));

    var addr = SockAddrUn{ .sun_family = AF_UNIX, .sun_path = @splat(0) };
    @memcpy(addr.sun_path[0..sock_path.len], sock_path);
    const addr_len: u32 = @intCast(@offsetOf(SockAddrUn, "sun_path") + sock_path.len + 1);
    if (connect(fd, &addr, addr_len) != 0) return;

    const req = "{\"action\":\"list\"}\n";
    if (send(fd, req.ptr, req.len, 0) != @as(isize, @intCast(req.len))) return;

    var buf: [16384]u8 = undefined;
    var total: usize = 0;
    while (total < buf.len) {
        const n = recv(fd, buf[total..].ptr, buf.len - total, 0);
        if (n <= 0) break;
        total += @intCast(n);
        if (std.mem.indexOfScalar(u8, buf[0..total], '\n') != null) break;
    }
    if (total == 0) return;
    parseDaemonResponse(buf[0..total], state);
}

fn probeDaemonDir(dir_path: []const u8, state: *ProbeState) void {
    var dir_z: [512]u8 = undefined;
    if (dir_path.len == 0 or dir_path.len >= dir_z.len) return;
    @memcpy(dir_z[0..dir_path.len], dir_path);
    dir_z[dir_path.len] = 0;

    const dp = opendir(@ptrCast(&dir_z)) orelse return;
    defer _ = closedir(dp);

    var path_buf: [640]u8 = undefined;
    while (readdir(dp)) |entry| {
        const name_z: [*:0]const u8 = @ptrCast(&entry.d_name);
        const name = std.mem.span(name_z);
        if (!std.mem.startsWith(u8, name, "d-") or !std.mem.endsWith(u8, name, ".sock")) continue;
        const full = std.fmt.bufPrint(&path_buf, "{s}/{s}", .{ dir_path, name }) catch continue;
        querySocket(full, state);
    }
}

const MemInfo = struct {
    mem_avail_mib: f64 = 0.0,
    mem_total_mib: f64 = 0.0,
    swap_free_mib: f64 = 0.0,
    swap_total_mib: f64 = 0.0,
};

fn parseMemKb(text: []const u8, key: []const u8) f64 {
    const idx = std.mem.indexOf(u8, text, key) orelse return 0.0;
    const after = skipWs(text, idx + key.len);
    return parseFloatPrefix(text[after..]) / 1024.0;
}

fn readMemInfo() MemInfo {
    var info = MemInfo{};
    const fp = fopen("/proc/meminfo", "rb") orelse return info;
    defer _ = fclose(fp);
    var buf: [8192]u8 = undefined;
    const n = fread(&buf, 1, buf.len, fp);
    if (n == 0) return info;
    const text = buf[0..n];
    info.mem_avail_mib = parseMemKb(text, "MemAvailable:");
    info.mem_total_mib = parseMemKb(text, "MemTotal:");
    info.swap_free_mib = parseMemKb(text, "SwapFree:");
    info.swap_total_mib = parseMemKb(text, "SwapTotal:");
    return info;
}

fn formatSummary(buf: []u8, state: *const ProbeState) []const u8 {
    if (state.alive_daemons == 0) return "";
    if (state.session_count == 0) return "running (0 warm sessions)";

    var off: usize = 0;
    const noun = if (state.session_count == 1) "session" else "sessions";
    const head = std.fmt.bufPrint(buf[off..], "{d} warm {s} (", .{ state.session_count, noun }) catch return "";
    off += head.len;

    if (state.total_rss_mib > 0.0) {
        const rss_txt = std.fmt.bufPrint(buf[off..], "{d:.0} MiB: ", .{state.total_rss_mib}) catch return "";
        off += rss_txt.len;
    }

    var i: usize = 0;
    while (i < state.names_stored) : (i += 1) {
        if (i > 0) {
            const sep = std.fmt.bufPrint(buf[off..], ", ", .{}) catch return "";
            off += sep.len;
        }
        const part = std.fmt.bufPrint(buf[off..], "{s}", .{state.names_buf[i][0..state.names_len[i]]}) catch return "";
        off += part.len;
    }

    if (state.session_count > 3) {
        const extra = std.fmt.bufPrint(buf[off..], " (+{d} more)", .{state.session_count - 3}) catch return "";
        off += extra.len;
    }
    const tail = std.fmt.bufPrint(buf[off..], ")", .{}) catch return "";
    off += tail.len;
    return buf[0..off];
}

pub fn main(init: std.process.Init.Minimal) u8 {
    var want_mem = false;
    var want_json = false;
    var override_dir: []const u8 = "";

    const args = init.args.vector;
    var i: usize = 1;
    while (i < args.len) : (i += 1) {
        const a = std.mem.span(args[i]);
        if (std.mem.eql(u8, a, "--mem")) {
            want_mem = true;
        } else if (std.mem.eql(u8, a, "--json")) {
            want_json = true;
        } else if (std.mem.eql(u8, a, "--dir")) {
            if (i + 1 >= args.len) return 2;
            i += 1;
            override_dir = std.mem.span(args[i]);
        } else if (std.mem.eql(u8, a, "-h") or std.mem.eql(u8, a, "--help")) {
            const help =
                "Usage: julia-daemon-probe [--dir <path>] [--mem] [--json]\n";
            writeAll(1, help);
            return 0;
        } else {
            return 2;
        }
    }

    var dir_buf: [512]u8 = undefined;
    var dir_path: []const u8 = override_dir;
    if (dir_path.len == 0) {
        if (getenv("JULIA_MCP_DAEMON_DIR")) |p| {
            const s = std.mem.span(p);
            if (s.len > 0) dir_path = s;
        }
    }
    if (dir_path.len == 0) {
        const home = if (getenv("HOME")) |home_z| std.mem.span(home_z) else "";
        dir_path = std.fmt.bufPrint(&dir_buf, "{s}/.cache/julia-mcp", .{home}) catch "";
    }

    var state = ProbeState{};
    if (dir_path.len > 0) probeDaemonDir(dir_path, &state);
    const mem = if (want_mem or want_json) readMemInfo() else MemInfo{};

    var sum_buf: [512]u8 = undefined;
    const summary = formatSummary(&sum_buf, &state);

    var out_buf: [1024]u8 = undefined;
    if (want_json) {
        const line = std.fmt.bufPrint(
            &out_buf,
            "{{\"alive\":{d},\"sessions\":{d},\"rss_mib\":{d:.1},\"summary\":\"{s}\",\"mem_avail_mib\":{d:.0},\"mem_total_mib\":{d:.0},\"swap_free_mib\":{d:.0},\"swap_total_mib\":{d:.0}}}\n",
            .{
                state.alive_daemons,
                state.session_count,
                state.total_rss_mib,
                summary,
                mem.mem_avail_mib,
                mem.mem_total_mib,
                mem.swap_free_mib,
                mem.swap_total_mib,
            },
        ) catch return 1;
        writeAll(1, line);
    } else if (want_mem) {
        const line = if (summary.len > 0)
            std.fmt.bufPrint(
                &out_buf,
                "{s}\nMemAvailable {d:.0}/{d:.0} MiB, SwapFree {d:.0}/{d:.0} MiB\n",
                .{ summary, mem.mem_avail_mib, mem.mem_total_mib, mem.swap_free_mib, mem.swap_total_mib },
            ) catch return 1
        else
            std.fmt.bufPrint(
                &out_buf,
                "MemAvailable {d:.0}/{d:.0} MiB, SwapFree {d:.0}/{d:.0} MiB\n",
                .{ mem.mem_avail_mib, mem.mem_total_mib, mem.swap_free_mib, mem.swap_total_mib },
            ) catch return 1;
        writeAll(1, line);
    } else if (summary.len > 0) {
        const line = std.fmt.bufPrint(&out_buf, "{s}\n", .{summary}) catch return 1;
        writeAll(1, line);
    }
    return 0;
}
