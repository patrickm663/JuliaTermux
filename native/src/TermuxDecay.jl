module TermuxDecay
using PrecompileTools: @compile_workload
include("../../DecayLab.jl")

@compile_workload begin
    DecayLab.check()
end
end
