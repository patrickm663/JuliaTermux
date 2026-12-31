module DecayLab
using OrdinaryDiffEqTsit5, SciMLBase, ForwardDiff
include("decay.jl")

function check()
    @assert isapprox(endpoint(0.5), exp(-1); atol=1e-8)
    gradient = ForwardDiff.derivative(loss, 0.5)
    @assert isapprox(gradient, -4exp(-1)*(exp(-1)-exp(-1.4)); atol=1e-8)
    out = zeros(256)
    batch!(out)
    return out
end
end
