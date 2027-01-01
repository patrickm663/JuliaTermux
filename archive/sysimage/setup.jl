using Pkg
open(joinpath(@__DIR__, "..", "logs", "sysimage-pkg.log"), "w") do io
    Pkg.activate(@__DIR__; io)
    if isfile(joinpath(@__DIR__, "Manifest.toml"))
        Pkg.instantiate(;io)
    else
        Pkg.add("PackageCompiler";io)
    end
end
