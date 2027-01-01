function rk4_decay(k::Float64, t_end::Float64, steps::Int64)::Float64
    dt = t_end / Float64(steps)
    u = 1.0
    for _ in 1:steps
        k1 = -k * u
        k2 = -k * (u + 0.5 * dt * k1)
        k3 = -k * (u + 0.5 * dt * k2)
        k4 = -k * (u + dt * k3)
        u += (dt / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4)
    end
    return u
end

function @main(args::Vector{String})::Cint
    val = rk4_decay(0.7, 2.0, 2000)
    exact = exp(-1.4)
    err = abs(val - exact)
    println(Core.stdout, "rk4_decay=", val, " exact=", exact, " abs_err=", err)
    return err < 1e-9 ? Cint(0) : Cint(1)
end
