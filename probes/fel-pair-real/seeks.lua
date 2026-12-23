-- Seek through the title: at each SEEKS fraction show SPAN seconds, then go on.
local at = {}
for v in os.getenv("SEEKS"):gmatch("[^,]+") do at[#at + 1] = tonumber(v) end
local span, i, from = tonumber(os.getenv("SPAN")), 0, nil
mp.register_event("playback-restart", function()
    from = mp.get_property_number("time-pos")
    mp.msg.info(("RESTART %d at %.3f"):format(i, from or -1))
end)
mp.add_periodic_timer(0.02, function()
    local now = mp.get_property_number("time-pos")
    if not from or not now or now < from + span then return end
    from, i = nil, i + 1
    if i > #at then mp.command("quit") return end
    local mode = i % 2 == 0 and "exact" or "keyframes"
    local to = at[i] * mp.get_property_number("duration")
    mp.msg.info(("SEEK %d %s %.3f"):format(i, mode, to))
    mp.commandv("seek", to, "absolute+" .. mode)
end)
