if isinteractive()
    function enable_revise()
        @eval using Revise
        return nothing
    end
end
