@testitem "Synthetic decay and gradient" begin
    rates = TermuxDecay.DecayLab.check()
    @test length(rates) == 256
    @test maximum(abs, rates .- 0.7) < 0.001
end
