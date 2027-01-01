// Zero-allocation streaming numeric CSV loader for Julia (aarch64-linux-gnu).
// Uses only C open/read/close and std.fmt.parseFloat to stay Zig 0.17+ clean.

const std = @import("std");

const O_RDONLY: c_int = 0;
const CHUNK_SIZE: usize = 65536;
const MAX_LINE: usize = 16384;

extern "c" fn open(path: [*:0]const u8, flags: c_int, ...) c_int;
extern "c" fn read(fd: c_int, buf: [*]u8, count: usize) isize;
extern "c" fn close(fd: c_int) c_int;

fn trimField(s: []const u8) []const u8 {
    return std.mem.trim(u8, s, " \t\r");
}

fn isLineBlank(s: []const u8) bool {
    return trimField(s).len == 0;
}

fn countCols(line: []const u8, delim: u8) i64 {
    var cols: i64 = 1;
    for (line) |ch| {
        if (ch == delim) cols += 1;
    }
    return cols;
}

fn parseNumericToken(raw: []const u8) !f64 {
    const tok = trimField(raw);
    if (tok.len == 0 or
        std.mem.eql(u8, tok, "NA") or
        std.mem.eql(u8, tok, "NaN") or
        std.mem.eql(u8, tok, "nan"))
    {
        return std.math.nan(f64);
    }
    return std.fmt.parseFloat(f64, tok);
}

fn forEachLine(
    path: [*:0]const u8,
    ctx: anytype,
    comptime callback: fn (@TypeOf(ctx), []const u8) i32,
) i32 {
    const fd = open(path, O_RDONLY);
    if (fd < 0) return -1;
    defer _ = close(fd);

    var chunk: [CHUNK_SIZE]u8 = undefined;
    var line_buf: [MAX_LINE]u8 = undefined;
    var line_len: usize = 0;

    while (true) {
        const n_raw = read(fd, &chunk, chunk.len);
        if (n_raw < 0) return -1;
        if (n_raw == 0) break;
        const n: usize = @intCast(n_raw);

        var start: usize = 0;
        var i: usize = 0;
        while (i < n) : (i += 1) {
            if (chunk[i] == '\n') {
                const seg = chunk[start..i];
                if (line_len == 0) {
                    const rc = callback(ctx, seg);
                    if (rc != 0) return rc;
                } else {
                    if (line_len + seg.len > line_buf.len) return -5;
                    @memcpy(line_buf[line_len .. line_len + seg.len], seg);
                    const rc = callback(ctx, line_buf[0 .. line_len + seg.len]);
                    if (rc != 0) return rc;
                    line_len = 0;
                }
                start = i + 1;
            }
        }
        if (start < n) {
            const rem = chunk[start..n];
            if (line_len + rem.len > line_buf.len) return -5;
            @memcpy(line_buf[line_len .. line_len + rem.len], rem);
            line_len += rem.len;
        }
    }

    if (line_len > 0) {
        const rc = callback(ctx, line_buf[0..line_len]);
        if (rc != 0) return rc;
    }
    return 0;
}

const ShapeCtx = struct {
    delim: u8,
    skip_header: bool,
    saw_header: bool = false,
    rows: i64 = 0,
    cols: i64 = 0,
};

fn onShapeLine(ctx: *ShapeCtx, raw_line: []const u8) i32 {
    if (isLineBlank(raw_line)) return 0;
    const line = std.mem.trimEnd(u8, raw_line, "\r");
    if (ctx.skip_header and !ctx.saw_header) {
        ctx.saw_header = true;
        ctx.cols = countCols(line, ctx.delim);
        return 0;
    }
    const c = countCols(line, ctx.delim);
    if (ctx.cols == 0) {
        ctx.cols = c;
    } else if (c != ctx.cols) {
        return -3;
    }
    ctx.rows += 1;
    return 0;
}

export fn fast_csv_shape(
    path: [*:0]const u8,
    delim: u8,
    has_header: i32,
    out_rows: *i64,
    out_cols: *i64,
) callconv(.c) i32 {
    var ctx = ShapeCtx{
        .delim = delim,
        .skip_header = has_header != 0,
    };
    const rc = forEachLine(path, &ctx, onShapeLine);
    if (rc != 0) return rc;
    if (ctx.rows == 0 or ctx.cols == 0) return -2;
    out_rows.* = ctx.rows;
    out_cols.* = ctx.cols;
    return 0;
}

const ReadCtx = struct {
    delim: u8,
    skip_header: bool,
    saw_header: bool = false,
    out_buf: [*]f64,
    nrows: usize,
    ncols: usize,
    col_major: bool,
    row: usize = 0,
};

fn onReadLine(ctx: *ReadCtx, raw_line: []const u8) i32 {
    if (isLineBlank(raw_line)) return 0;
    const line = std.mem.trimEnd(u8, raw_line, "\r");
    if (ctx.skip_header and !ctx.saw_header) {
        ctx.saw_header = true;
        return 0;
    }
    if (ctx.row >= ctx.nrows) return -3;

    var col: usize = 0;
    var start: usize = 0;
    var i: usize = 0;
    while (i <= line.len) : (i += 1) {
        if (i == line.len or line[i] == ctx.delim) {
            if (col >= ctx.ncols) return -3;
            const val = parseNumericToken(line[start..i]) catch return -4;
            const idx = if (ctx.col_major)
                col * ctx.nrows + ctx.row
            else
                ctx.row * ctx.ncols + col;
            ctx.out_buf[idx] = val;
            col += 1;
            start = i + 1;
        }
    }
    if (col != ctx.ncols) return -3;
    ctx.row += 1;
    return 0;
}

export fn fast_csv_read_f64(
    path: [*:0]const u8,
    delim: u8,
    has_header: i32,
    out_buf: [*]f64,
    nrows: i64,
    ncols: i64,
    col_major: i32,
) callconv(.c) i32 {
    if (nrows <= 0 or ncols <= 0) return -3;
    var ctx = ReadCtx{
        .delim = delim,
        .skip_header = has_header != 0,
        .out_buf = out_buf,
        .nrows = @intCast(nrows),
        .ncols = @intCast(ncols),
        .col_major = col_major != 0,
    };
    const rc = forEachLine(path, &ctx, onReadLine);
    if (rc != 0) return rc;
    if (ctx.row != ctx.nrows) return -3;
    return 0;
}
