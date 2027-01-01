if ARGS[1] == "native"
    using TermuxDecay: DecayLab
else
    include("../DecayLab.jl")
end
results = DecayLab.check()
println("ready ", VERSION, " ", Threads.nthreads())
flush(stdout)
write(ARGS[2], results)
function measure()
    samples = [(@elapsed DecayLab.check()) for _ in 1:5]
    peak = Sys.maxrss() / 2^20
    if ARGS[1] == "native"
        @assert any(line -> occursin("/TermuxDecay/", line) && occursin(".so", line),
                    eachline("/proc/self/maps"))
    end
    masks = Vector{String}(undef, Threads.nthreads())
    Threads.@threads :static for i in eachindex(masks)
        masks[i] = match(r"Cpus_allowed_list:\s*(\S+)", read("/proc/thread-self/status", String))[1]
    end
    println(sort(samples)[3], " ", peak, " ", join(masks, ";"))
end
measure()
