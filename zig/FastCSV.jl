module FastCSV

using Libdl

const _HANDLE = Ref{Ptr{Cvoid}}(C_NULL)
const _SHAPE_FN = Ref{Ptr{Cvoid}}(C_NULL)
const _READ_FN = Ref{Ptr{Cvoid}}(C_NULL)

function _so_path()::String
    override = get(ENV, "JULIA_TERMUX_FAST_CSV_SO", "")
    !isempty(override) && return override
    return joinpath(homedir(), ".local", "lib", "libtermux_fast_csv.so")
end

function _ensure_loaded()
    if _HANDLE[] == C_NULL
        path = _so_path()
        isfile(path) || error("libtermux_fast_csv.so not found at $path. Run `bash zig/build.sh` first.")
        h = dlopen(path)
        _HANDLE[] = h
        _SHAPE_FN[] = dlsym(h, :fast_csv_shape)
        _READ_FN[] = dlsym(h, :fast_csv_read_f64)
    end
    return nothing
end

function _read_header(path::String, delim::Char, has_header::Bool, ncols::Int)::Vector{String}
    has_header || return ["col$i" for i in 1:ncols]
    names = open(path, "r") do io
        for line in eachline(io)
            stripped = strip(line)
            isempty(stripped) && continue
            return [String(strip(s)) for s in split(rstrip(line, '\r'), delim)]
        end
        return ["col$i" for i in 1:ncols]
    end
    return names
end

function _check_rc(rc::Int32, path::String)
    rc == 0 && return nothing
    rc == -1 && error("FastCSV: failed to open or read $path")
    rc == -2 && error("FastCSV: empty CSV file $path")
    rc == -3 && error("FastCSV: ragged row or shape mismatch in $path")
    rc == -4 && error("FastCSV: failed to parse numeric field in $path")
    rc == -5 && error("FastCSV: line exceeds 16 KiB buffer in $path")
    error("FastCSV: unexpected error code $rc on $path")
end

"""
    read_matrix(path; delim=',', header=true) -> (Matrix{Float64}, Vector{String})

Stream numeric CSV rows directly into a column-major `Matrix{Float64}` via Zig.
"""
function read_matrix(path::AbstractString; delim::Char=',', header::Bool=true)
    _ensure_loaded()
    p = String(path)
    d = UInt8(delim)
    hh = Int32(header ? 1 : 0)
    nrows = Ref{Int64}(0)
    ncols = Ref{Int64}(0)
    rc = ccall(
        _SHAPE_FN[], Int32,
        (Cstring, UInt8, Int32, Ptr{Int64}, Ptr{Int64}),
        p, d, hh, nrows, ncols,
    )
    _check_rc(rc, p)

    mat = Matrix{Float64}(undef, Int(nrows[]), Int(ncols[]))
    rc2 = ccall(
        _READ_FN[], Int32,
        (Cstring, UInt8, Int32, Ptr{Float64}, Int64, Int64, Int32),
        p, d, hh, mat, nrows[], ncols[], Int32(1),
    )
    _check_rc(rc2, p)
    names = _read_header(p, delim, header, Int(ncols[]))
    return mat, names
end

"""
    read_columns(path; delim=',', header=true) -> Dict{String, Vector{Float64}}
"""
function read_columns(path::AbstractString; delim::Char=',', header::Bool=true)
    mat, names = read_matrix(path; delim, header)
    return Dict{String,Vector{Float64}}(names[j] => mat[:, j] for j in eachindex(names))
end

end # module
