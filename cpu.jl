"""Report available CPU metadata without inventing per-core timings on Android."""
function cpu_report(probe=Sys.cpu_info)
    records = try
        probe()
    catch err
        err isa Base.IOError && err.code == Base.UV_EACCES || rethrow()
        nothing
    end
    allowed = match(r"Cpus_allowed_list:\s*(\S+)", read("/proc/self/status", String))
    return (; target=Sys.CPU_NAME, logical=Sys.CPU_THREADS,
            allowed=allowed === nothing ? missing : String(allowed.captures[1]),
            per_core=records === nothing ? :permission_denied : length(records))
end
