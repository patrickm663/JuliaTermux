using PackageCompiler
root = dirname(@__DIR__)
PackageCompiler.create_sysimage(
    [:OrdinaryDiffEqTsit5, :SciMLBase, :ForwardDiff];
    project=root, sysimage_path=abspath(only(ARGS)),
    script=joinpath(@__DIR__, "workload.jl"),
    incremental=true, cpu_target="native", include_transitive_dependencies=false,
    sysimage_build_args=`--heap-size-hint=1050M -O1`, show_timing=true,
)
