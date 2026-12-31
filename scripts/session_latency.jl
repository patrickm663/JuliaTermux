# Time the same synthetic workload before and after compilation in one process.
start = time_ns()
include("../warmup.jl")
first_s = (time_ns() - start) / 1e9

function measure()
    samples = Float64[]
    for _ in 1:5
        elapsed = @elapsed Base.invokelatest(DecayLab.check)
        push!(samples, elapsed)
    end
    println("julia,threads,first_s,repeat1_s,repeat2_s,repeat3_s,repeat4_s,repeat5_s,median_repeat_s,peak_mib")
    println(join((VERSION, Threads.nthreads(), first_s, samples..., sort(samples)[3], Sys.maxrss()/2^20), ","))
end
measure()
