function endpoint(k)
    prob = ODEProblem((u,p,t)->-p*u, one(k), (0.,2.), k)
    sol = solve(prob, Tsit5(); abstol=1e-10, reltol=1e-10, save_everystep=false)
    @assert SciMLBase.successful_retcode(sol) && all(isfinite,sol.u)
    return last(sol.u)
end
loss(k) = abs2(endpoint(k)-exp(-1.4))
function fit(k)
    for _ in 1:16
        k -= 0.8*ForwardDiff.derivative(loss,k)
    end
    @assert isfinite(k) && abs(k-0.7)<0.001
    k
end
function batch!(out)
    Threads.@threads for i in eachindex(out)
        out[i] = fit(0.5+0.3*i/length(out))
    end
end
