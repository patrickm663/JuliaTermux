# The parent measures elapsed time from process launch to the first flushed line.
if !isdefined(Main, :DecayLab)
    include("../DecayLab.jl")
end
results = DecayLab.check()
println("ready ", VERSION, " ", Threads.nthreads())
flush(stdout)
write(only(ARGS), results)
function repeated()
    times = [(@elapsed DecayLab.check()) for _ in 1:5]
    return sort(times)[3]
end
println(repeated(), " ", Sys.maxrss() / 2^20)
