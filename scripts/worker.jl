using Sockets
const socket_path = ARGS[1]
const idle = parse(Int, ARGS[2])
const revise = ARGS[3] == "1"
const project = Base.active_project()
const root = dirname(project)
function snapshot()
    names = ["Project.toml", "JuliaProject.toml", "LocalPreferences.toml", ".jwarm.jl"]
    for prefix in ("Manifest", "JuliaManifest")
        push!(names, prefix * ".toml", "$prefix-v$(VERSION.major).$(VERSION.minor).toml")
    end
    return [isfile(path) ? read(path) : nothing for path in joinpath.(root, names)]
end
const initial = snapshot()
stale() = Base.active_project() != project || initial != snapshot()
empty!(ARGS)
revise && (@eval import Revise)
isfile(joinpath(root, ".jwarm.jl")) && include(joinpath(root, ".jwarm.jl"))

function execute(kind, dir, source, args)
    job = Module(:Job)
    isdefined(Main, :jwarm_init) && Main.jwarm_init(job)
    Core.eval(job, :(include(path) = Base.include(@__MODULE__, path)))
    old_program = PROGRAM_FILE
    try
        append!(ARGS, args)
        Base.PROGRAM_FILE = kind == "run" ? source : ""
        cd(dir) do
            if kind == "run"
                Base.include(job, source)
            else
                Base.include_string(job, source, "command")
            end
        end
    finally
        empty!(ARGS)
        Base.PROGRAM_FILE = old_program
    end
    return nothing
end

function handle(client)
    size = ntoh(read(client, UInt32))
    fields = split(String(read(client, size)), '\0')
    kind = first(fields)
    if kind == "status" || kind == "stop"
        println(client, kind == "stop" ? "stopping" : stale() ? "stale" : "ready",
                " pid=", getpid(), " Julia=", VERSION, " threads=", Threads.nthreads(),
                " idle=", idle, " revise=", revise, " project=", root)
        return kind == "stop"
    end
    @assert kind in ("run", "-e")
    _, output, dir, source, args... = fields
    ok = redirect_stdio(stdout=joinpath(output, "out"), stderr=joinpath(output, "err")) do
        try
            stale() && error("Project changed. Stop and restart jwarm.")
            revise && Revise.revise()
            Base.invokelatest(execute, kind, dir, String(source), args)
            true
        catch e
            showerror(stderr, e, catch_backtrace())
            println(stderr)
            false
        end
    end
    println(client, ok ? "ok" : "failed")
    return false
end

function serve()
    server = listen(socket_path)
    try
        while true
            timer = Timer(_ -> close(server), idle)
            client = try
                accept(server)
            catch
                isopen(server) && rethrow()
                break
            finally
                close(timer)
            end
            try
                handle(client) && break
            catch e
                showerror(stderr, e, catch_backtrace())
                println(stderr)
                flush(stderr)
            finally
                close(client)
            end
        end
    finally
        close(server)
    end
end
serve()
