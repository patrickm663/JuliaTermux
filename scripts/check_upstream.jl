using Pkg, TOML, UUIDs
include("check_cpu.jl")

# Resolve independently of the benchmark manifest and the user's dev copy.
versions = TOML.parsefile(only(ARGS))
latest = maximum(VersionNumber(v) for (v, info) in versions
                 if !get(info, "yanked", false) && isempty(VersionNumber(v).prerelease))
println("Testing LuxLib $latest on Julia $VERSION")
if haskey(ENV, "GITHUB_OUTPUT")
    open(ENV["GITHUB_OUTPUT"], "a") do io
        println(io, "version=$latest")
    end
end

tmp = mktempdir()
uuid = UUID("82251201-b29d-42c6-8e01-566dec8acb11")
patched = joinpath(tmp, "LuxLib")
helper = joinpath(@__DIR__, "..", "apply_luxlib.py")
mkpath("logs")
open("logs/upstream-pkg.log", "w") do io
    Pkg.activate(tmp; io)
    Pkg.add(PackageSpec(name="LuxLib", uuid=uuid, version=latest); io)
    dep = Pkg.dependencies()[uuid]
    @assert dep.version == latest
    @assert dep.tree_hash == versions[string(latest)]["git-tree-sha1"]
    report = read(`python3 $helper $(dep.source) $patched`, String)
    print(report)
    second = joinpath(tmp, "second")
    run(pipeline(`python3 $helper $patched $second`; stdout=devnull))
    run(`diff -qr $patched $second`)
    if occursin("added CPU fallback", report)
        check_cpu(patched)
    elseif haskey(ENV, "GITHUB_OUTPUT")
        open(ENV["GITHUB_OUTPUT"], "a") do out
            println(out, "review=true")
        end
    end
    Pkg.develop(path=patched; io)
end

using LuxLib
@assert realpath(pkgdir(LuxLib)) == realpath(patched)
@assert pkgversion(LuxLib) == latest
a = reshape(Float32[1, 2, 3, 4], 2, 2, 1)
@assert LuxLib.batched_matmul(a, a) == reshape(Float32[7, 10, 15, 22], 2, 2, 1)
println("Patched LuxLib $latest loaded and passed batched_matmul")
