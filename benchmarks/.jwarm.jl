include("warmup.jl")
jwarm_init(job) = Core.eval(job, :(using Main.DecayLab))
