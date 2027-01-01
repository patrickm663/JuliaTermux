# The optional image already contains this module.
if !isdefined(Main, :DecayLab)
    include("DecayLab.jl")
end
DecayLab.check()
nothing
