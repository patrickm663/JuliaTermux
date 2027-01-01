using Printf

include("FastCSV.jl")

function julia_read_matrix(path::String; delim::Char=',', header::Bool=true)
    lines = readlines(path)
    start_idx = header ? 2 : 1
    ncols = length(split(rstrip(lines[1], '\r'), delim))
    nrows = length(lines) - (start_idx - 1)
    mat = Matrix{Float64}(undef, nrows, ncols)
    for r in 1:nrows
        parts = split(rstrip(lines[r + start_idx - 1], '\r'), delim)
        @inbounds for c in 1:ncols
            mat[r, c] = parse(Float64, parts[c])
        end
    end
    return mat
end

function make_csv(path::String, nrows::Int, ncols::Int)
    open(path, "w") do io
        println(io, join(["x$c" for c in 1:ncols], ","))
        for r in 1:nrows
            for c in 1:ncols
                c > 1 && print(io, ',')
                v = sin(0.013 * r + 0.37 * c) * (c == ncols ? 1e-4 : 100.0)
                print(io, v)
            end
            println(io)
        end
    end
end

function median_stats(f)
    f() # warm up
    times = Float64[]
    allocs = Int64[]
    for _ in 1:5
        res = @timed f()
        push!(times, res.time * 1000.0)
        push!(allocs, res.bytes)
    end
    sort!(times)
    sort!(allocs)
    return times[3], allocs[3] / 1024^2
end

function main()
    nrows, ncols = 100_000, 8
    mktempdir() do dir
        csv_path = joinpath(dir, "bench.csv")
        make_csv(csv_path, nrows, ncols)
        size_mib = filesize(csv_path) / 1024^2

        zig_mat, names = FastCSV.read_matrix(csv_path)
        jl_mat = julia_read_matrix(csv_path)
        diff = maximum(abs, zig_mat .- jl_mat)
        @assert size(zig_mat) == (nrows, ncols)
        @assert length(names) == ncols
        @assert diff == 0.0 "Mismatch: $diff"

        zig_ms, zig_mib = median_stats(() -> FastCSV.read_matrix(csv_path))
        jl_ms, jl_mib = median_stats(() -> julia_read_matrix(csv_path))

        println("loader,rows,cols,file_mib,median_ms,alloc_mib,max_abs_diff")
        @printf("zig_fast_csv,%d,%d,%.3f,%.3f,%.3f,%.1e\n", nrows, ncols, size_mib, zig_ms, zig_mib, diff)
        @printf("julia_split_parse,%d,%d,%.3f,%.3f,%.3f,%.1e\n", nrows, ncols, size_mib, jl_ms, jl_mib, diff)
    end
end

main()
