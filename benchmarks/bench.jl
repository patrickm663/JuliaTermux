# Synthetic exponential decay with an analytic solution and gradient.
load_s = @elapsed begin
    using OrdinaryDiffEqTsit5, SciMLBase, ForwardDiff, LinearAlgebra
end
BLAS.set_num_threads(1)
include("decay.jl")
function median_ms(f)
    f()
    times = [(@elapsed f()) for _ in 1:5]
    1000*sort(times)[3]
end
function runbench()
    first_s = @elapsed begin
        @assert isapprox(endpoint(0.5),exp(-1); atol=1e-8)
        @assert isapprox(ForwardDiff.derivative(loss,0.5),-4exp(-1)*(exp(-1)-exp(-1.4)); atol=1e-8)
    end
    out = zeros(256)
    batch = median_ms(()->batch!(out))
    A = fill(0.25,512,512)
    C = similar(A)
    gemm = median_ms(()->mul!(C,A,A))
    @assert all(==(32.),C)
    cpu = match(r"Cpus_allowed_list:\s*(\S+)",read("/proc/self/status",String)).captures[1]
    println(join((VERSION,Threads.nthreads(),cpu,BLAS.get_num_threads(),load_s,first_s,batch,gemm,Sys.maxrss()/2^20),","))
end
runbench()
