include(joinpath(@__DIR__, "..", "DecayLab.jl"))
# Compile the actual model types without running a threaded solve during image generation.
@assert precompile(DecayLab.endpoint, (Float64,))
@assert precompile(DecayLab.fit, (Float64,))
@assert precompile(DecayLab.batch!, (Vector{Float64},))
@assert precompile(DecayLab.check, ())
