using TermuxDecay

function current_rss_mib()
    status = read("/proc/self/status", String)
    m = match(r"^VmRSS:\s*(\d+)\s*kB"m, status)
    return m === nothing ? NaN : parse(Float64, m.captures[1]) / 1024.0
end

function churn_phase()
    # Keep a few multi-threaded scratch buffers briefly so glibc arenas expand,
    # then drop references and let GC + malloc_trim run.
    held = Vector{Vector{Float64}}(undef, 16)
    for round in 1:6
        Threads.@threads :static for i in 1:length(held)
            v = Vector{Float64}(undef, 1_310_720) # 10 MiB each (~160 MiB total)
            @inbounds for j in 1:1024:length(v)
                v[j] = Float64(round + i)
            end
            held[i] = v
        end
        # Mix in realistic SciML / ForwardDiff allocations
        rates = TermuxDecay.DecayLab.check()
        @assert length(rates) == 256
    end
    # Also allocate/discard smaller jagged arrays to fragment glibc arenas.
    small = Vector{Vector{Float64}}(undef, 2000)
    for i in eachindex(small)
        small[i] = fill(Float64(i), 2048 + (i % 513))
    end
    return length(held) + length(small)
end

function main()
    config = ARGS[1]
    repeat = ARGS[2]
    # Warm up before timing GC / churn.
    TermuxDecay.DecayLab.check()
    GC.gc(true)

    gc0 = Base.gc_num()
    t0 = time_ns()
    n = churn_phase()
    elapsed_s = (time_ns() - t0) / 1e9
    gc1 = Base.gc_num()
    @assert n > 0

    gc_s = (gc1.total_time - gc0.total_time) / 1e9
    gc_pct = elapsed_s > 0 ? 100.0 * gc_s / elapsed_s : 0.0
    rss_before_gc = current_rss_mib()
    GC.gc(true)
    rss_after_gc = current_rss_mib()
    ccall(:malloc_trim, Cint, (Csize_t,), 0)
    rss_after_trim = current_rss_mib()
    trim_reclaimed = rss_after_gc - rss_after_trim
    peak_mib = Sys.maxrss() / 2^20

    opts = Base.JLOptions()
    arena = get(ENV, "MALLOC_ARENA_MAX", "unset")
    println(join((
        config, repeat, elapsed_s, gc_s, gc_pct, peak_mib,
        rss_before_gc, rss_after_gc, rss_after_trim, trim_reclaimed,
        opts.nmarkthreads, opts.nsweepthreads, arena,
    ), ","))
end

main()
