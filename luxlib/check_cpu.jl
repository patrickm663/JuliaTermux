# Exercise the actual patched declaration without changing Julia's Sys module.
function check_cpu(root)
    declarations = String[]
    for (dir, _, files) in walkdir(joinpath(root, "src")), file in files
        endswith(file, ".jl") || continue
        code = read(joinpath(dir, file), String)
        for m in eachmatch(r"(?ms)^[ \t]*const\s+CPU_MODEL\s*=\s*try\b.*?^[ \t]*end\b", code)
            push!(declarations, m.match)
        end
    end
    declaration = only(declarations)
    function simulate(probe)
        sandbox = Module()
        Core.eval(sandbox, :(const Sys = (cpu_info = $probe,)))
        return Base.include_string(sandbox, declaration * "\nCPU_MODEL")
    end
    @assert simulate(() -> [(model="Test CPU",)]) == "test cpu"
    denied = () -> throw(Base.IOError("uv_cpu_info", Base.UV_EACCES))
    @assert simulate(denied) == "unknown"
    println("Patched CPU declaration passed simulated normal and EACCES probes")
end
