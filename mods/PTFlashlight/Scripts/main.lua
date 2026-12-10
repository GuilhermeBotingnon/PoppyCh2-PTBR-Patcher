--[[
    PTFlashlight - flashlight toggle (F) and FPS cap toggle (F8)
    Poppy Playtime Chapter 2, Steam build of 2022-05-24 (UE 4.27), UE4SS v4.0.0.
    Single-player fan mod. Unofficial; contains no game content.

    What the 2022 build already has (read from the pak: /Game/Player/PlayerBP,
    /Game/Player/Components/Flashlight_Types, /Game/Assets/Environment_BPs/SetPlayerFlashLight):

      * The player pawn PlayerBP_C owns a SpotLightComponent called "F Light" (hidden by
        default, IES profile Flashlight_Big, bUseIESBrightness) on a SpringArm "Flashlight"
        that follows the camera, plus a PointLightComponent "F AmbientLight".
      * PlayerBP_C has the Blueprint event
            "Toggle Flashlight"(On? : bool, Flashlight Type : byte, SkipFadeIn : bool)
        Flashlight Type 0 = "Normal Flashlight" (cone 60, radius 1500),
                        1 = "Vent Flashlight"   (cone 40, radius 1200).
        Brightness = IESBrightnessScale = "Flashlight Intensity" * "FlashLight Base Brightness".
        The game only calls it from SetPlayerFlashLight trigger volumes and from checkpoints.
        Nothing is bound to the F key (the "Toggle Flashlight" action mapping has no handler).
      * The event is guarded by two DoOnce gates that reopen when its 3 s fade timelines
        finish, so a call can be silently ignored. That is why this mod calls the event
        (to keep the game's own bookkeeping in sync) and then also applies the wanted state
        directly to the components.

    If the pawn has no "F Light" (unknown pawn class), a SpotLightComponent is created at
    runtime and attached to the pawn's camera.

    Notes:
      * RegisterKeyBind callbacks run on the UE4SS event thread, so every action is forwarded
        to the game thread with ExecuteInGameThread.
      * UE4SS only fires a key bind when the held modifier keys match exactly. Shift (run) and
        Ctrl (crouch) are held a lot in this game, so every modifier combination is registered.
      * One physical press of F has been seen to arrive twice (the log showed ON and then OFF a
        fraction of a second apart). A second press that arrives within
        Config.FlashlightDebounceMs of the last accepted one is therefore ignored.
--]]

local UEHelpers = require("UEHelpers")

------------------------------------------------------------------------------------------
-- Configuration
------------------------------------------------------------------------------------------
local Config = {
    FlashlightKey = Key.F,
    FpsKey = Key.F8,

    -- Debounce of the flashlight key, in milliseconds: an F press that arrives less than this
    -- long after the last accepted one is ignored. 0 switches the debounce off.
    FlashlightDebounceMs = 250,

    -- Value used for "t.MaxFPS" when the cap is switched on. Switching it off sets 0 (unlimited).
    FpsCap = 60,

    -- "auto"    : use the game's own flashlight if the pawn has one, otherwise create a light
    -- "game"    : only ever use the game's own flashlight
    -- "created" : always use a runtime-created spot light (settings in Created below)
    Mode = "auto",

    -- Also call the game's "Toggle Flashlight" event so its state stays in sync.
    CallGameEvent = true,

    -- Multiplies the brightness of the game's own flashlight (1.0 = as designed by the game).
    BrightnessMultiplier = 1.0,

    -- Runtime-created spot light (fallback, or Mode = "created").
    Created = {
        Intensity = 4000.0,
        OuterConeAngle = 30.0,
        InnerConeAngle = 18.0,
        AttenuationRadius = 1500.0,
        CastShadows = true,
        IESProfile = "/Game/Assets/IES_Profiles/flashlight",
    },
}

------------------------------------------------------------------------------------------
-- Constants taken from the game's assets
------------------------------------------------------------------------------------------
local SPOT_LIGHT_CLASS = "/Script/Engine.SpotLightComponent"
local CAMERA_CLASS = "/Script/Engine.CameraComponent"
local SCENE_CLASS = "/Script/Engine.SceneComponent"

local GAME_LIGHT = "F Light"
local GAME_AMBIENT = "F AmbientLight"
local GAME_EVENT = "Toggle Flashlight"
local GAME_BASE_BRIGHTNESS = 0.0005 -- class default of "FlashLight Base Brightness"
local GAME_AMBIENT_FACTOR = 0.25
local GAME_TYPES = {
    [0] = { Cone = 60.0, Radius = 1500.0 }, -- Normal Flashlight
    [1] = { Cone = 40.0, Radius = 1200.0 }, -- Vent Flashlight
}

local MOBILITY_MOVABLE = 2      -- EComponentMobility::Movable
local ATTACH_SNAP_TO_TARGET = 2 -- EAttachmentRule::SnapToTarget

local State = {
    FpsCapped = false,
    Created = nil,      -- runtime-created SpotLightComponent
    CreatedOwner = nil, -- address of the pawn that owns it
}

------------------------------------------------------------------------------------------
-- Helpers
------------------------------------------------------------------------------------------
local function Log(fmt, ...)
    local ok, msg = pcall(string.format, fmt, ...)
    if not ok then
        msg = tostring(fmt)
    end
    print("[PTFlashlight] " .. msg .. "\n")
end

-- True only for a live UObject / UFunction wrapper.
local function IsValid(obj)
    if type(obj) ~= "userdata" then
        return false
    end
    local ok, valid = pcall(function()
        return obj:IsValid()
    end)
    return ok and valid == true
end

-- Reads a property (or function) by name. Returns nil when the read itself fails.
local function Get(obj, name)
    local ok, value = pcall(function()
        return obj[name]
    end)
    if ok then
        return value
    end
    return nil
end

local function Set(obj, name, value)
    local ok, err = pcall(function()
        obj[name] = value
    end)
    if not ok then
        Log("could not set '%s': %s", name, tostring(err))
    end
    return ok
end

local function HasFunction(obj, name)
    return IsValid(Get(obj, name))
end

-- Calls UFunction 'name' on 'obj', same as obj:name(...). Works for names with spaces.
-- Returns ok, result.
local function Call(obj, name, ...)
    local args = table.pack(...)
    local ok, result = pcall(function()
        local fn = obj[name]
        if not IsValid(fn) then
            error("function not found", 0)
        end
        return fn(obj, table.unpack(args, 1, args.n))
    end)
    if not ok then
        Log("call '%s' failed: %s", name, tostring(result))
        return false, nil
    end
    return true, result
end

local function Num(value, default)
    if type(value) == "number" then
        return value + 0.0
    end
    return default
end

local function Name(obj)
    local ok, name = pcall(function()
        return obj:GetFullName()
    end)
    if ok and type(name) == "string" then
        return name
    end
    return "<unknown>"
end

local function Address(obj)
    local ok, addr = pcall(function()
        return obj:GetAddress()
    end)
    if ok then
        return addr
    end
    return nil
end

local function IsA(obj, className)
    local ok, result = pcall(function()
        return obj:IsA(className)
    end)
    return ok and result == true
end

local function FindClass(path)
    local ok, cls = pcall(StaticFindObject, path)
    if ok and IsValid(cls) then
        return cls
    end
    return nil
end

local function IdentityTransform()
    return {
        Rotation = { X = 0.0, Y = 0.0, Z = 0.0, W = 1.0 },
        Translation = { X = 0.0, Y = 0.0, Z = 0.0 },
        Scale3D = { X = 1.0, Y = 1.0, Z = 1.0 },
    }
end

------------------------------------------------------------------------------------------
-- Player lookup (done on every key press, so it survives level loads and respawns)
------------------------------------------------------------------------------------------
local function GetController()
    local ok, controller = pcall(UEHelpers.GetPlayerController)
    if ok and IsValid(controller) then
        return controller
    end
    return nil
end

local function GetPawn()
    local controller = GetController()
    if controller then
        local pawn = Get(controller, "Pawn")
        if IsValid(pawn) then
            return pawn
        end
    end
    local ok, pawn = pcall(FindFirstOf, "PlayerBP_C")
    if ok and IsValid(pawn) then
        return pawn
    end
    return nil
end

local function GetCamera(pawn)
    local camera = Get(pawn, "Camera") -- PlayerBP_C's CameraComponent variable
    if IsValid(camera) and IsA(camera, SCENE_CLASS) then
        return camera
    end
    local cameraClass = FindClass(CAMERA_CLASS)
    if cameraClass and HasFunction(pawn, "GetComponentByClass") then
        local ok, component = Call(pawn, "GetComponentByClass", cameraClass)
        if ok and IsValid(component) then
            return component
        end
    end
    return nil
end

local function IsLightOn(light)
    local ok, visible = Call(light, "IsVisible")
    return ok and visible == true
end

------------------------------------------------------------------------------------------
-- The game's own flashlight
------------------------------------------------------------------------------------------
local function GetGameFlashlight(pawn)
    local light = Get(pawn, GAME_LIGHT)
    if IsValid(light) and IsA(light, SPOT_LIGHT_CLASS) then
        return light
    end
    return nil
end

local function SetGameFlashlight(pawn, light, on)
    local flashlightType = math.tointeger(Get(pawn, "CurrentFlashlightType")) or 0
    local preset = GAME_TYPES[flashlightType]
    if not preset then
        flashlightType = 0
        preset = GAME_TYPES[0]
    end

    if Config.BrightnessMultiplier ~= 1.0 then
        Set(pawn, "FlashLight Base Brightness", GAME_BASE_BRIGHTNESS * Config.BrightnessMultiplier)
    end

    -- 1) Let the game do it its own way (SkipFadeIn = true: instant, and its gates reopen at once).
    if Config.CallGameEvent and HasFunction(pawn, GAME_EVENT) then
        Call(pawn, GAME_EVENT, on, flashlightType, true)
    end

    -- 2) Enforce the wanted state directly. Same values the game event uses, so this is a
    --    no-op when the event ran, and the whole job when the event ignored the call.
    local ambient = Get(pawn, GAME_AMBIENT)
    if not IsValid(ambient) then
        ambient = nil
    end

    if on then
        local intensity = Num(Get(pawn, "Flashlight Intensity"), 1.0)
        if intensity <= 0.0 then
            intensity = 1.0
        end
        local base = Num(Get(pawn, "FlashLight Base Brightness"), GAME_BASE_BRIGHTNESS)
        if base <= 0.0 then
            base = GAME_BASE_BRIGHTNESS * Config.BrightnessMultiplier
        end
        local coneScale = Num(Get(pawn, "Flashlight Outer Cone Dist"), 1.0)
        if coneScale <= 0.0 then
            coneScale = 1.0
        end

        Call(light, "SetAttenuationRadius", preset.Radius)
        Call(light, "SetOuterConeAngle", preset.Cone * coneScale)
        Call(light, "SetIESBrightnessScale", intensity * base)
        Call(light, "SetVisibility", true, false)
        if ambient then
            Call(ambient, "SetIntensity", GAME_AMBIENT_FACTOR * intensity)
            Call(ambient, "SetVisibility", true, false)
        end
    else
        Call(light, "SetVisibility", false, false)
        if ambient then
            Call(ambient, "SetVisibility", false, false)
        end
    end

    Set(pawn, "FlashlightOn", on)
    return IsLightOn(light) == on
end

------------------------------------------------------------------------------------------
-- Runtime-created flashlight (fallback)
------------------------------------------------------------------------------------------
local function FindIESProfile()
    local candidates = { Config.Created.IESProfile, "/Game/Assets/IES_Profiles/Flashlight_Big" }
    for _, package in ipairs(candidates) do
        if type(package) == "string" and package ~= "" then
            local assetName = package:match("([^/]+)$")
            if assetName then
                local objectPath = package .. "." .. assetName
                local okFind, found = pcall(StaticFindObject, objectPath)
                if okFind and IsValid(found) then
                    return found, objectPath
                end
                -- LoadAsset must run on the game thread (we are on it here).
                local okLoad, loaded = pcall(LoadAsset, objectPath)
                if okLoad and IsValid(loaded) then
                    return loaded, objectPath
                end
            end
        end
    end
    return nil, nil
end

local function CreateLight(pawn)
    local spotClass = FindClass(SPOT_LIGHT_CLASS)
    if not spotClass then
        Log("class %s not found", SPOT_LIGHT_CLASS)
        return nil
    end

    local light = nil

    -- a) AActor::AddComponentByClass: NewObject + RegisterComponent in one engine call.
    if HasFunction(pawn, "AddComponentByClass") then
        local ok, component = Call(pawn, "AddComponentByClass", spotClass, false, IdentityTransform(), false)
        if ok and IsValid(component) then
            light = component
        end
    end

    -- b) StaticConstructObject + AActor::FinishAddComponent (which calls RegisterComponent).
    if not light then
        local okConstruct, component = pcall(StaticConstructObject, spotClass, pawn)
        if okConstruct and IsValid(component) then
            if Call(pawn, "FinishAddComponent", component, false, IdentityTransform()) then
                light = component
            end
        else
            Log("StaticConstructObject failed: %s", tostring(component))
        end
    end

    if not light then
        Log("could not create a SpotLightComponent on %s", Name(pawn))
        return nil
    end

    Call(light, "SetMobility", MOBILITY_MOVABLE)

    local camera = GetCamera(pawn)
    if camera then
        local ok = Call(light, "K2_AttachToComponent", camera, NAME_None,
            ATTACH_SNAP_TO_TARGET, ATTACH_SNAP_TO_TARGET, ATTACH_SNAP_TO_TARGET, false)
        if ok then
            Log("runtime spot light attached to %s", Name(camera))
        end
    else
        Log("no CameraComponent on the pawn - the light stays on the pawn root")
    end

    local created = Config.Created
    Call(light, "SetIntensity", Num(created.Intensity, 4000.0))
    Call(light, "SetAttenuationRadius", Num(created.AttenuationRadius, 1500.0))
    Call(light, "SetOuterConeAngle", Num(created.OuterConeAngle, 30.0))
    Call(light, "SetInnerConeAngle", Num(created.InnerConeAngle, 18.0))
    Call(light, "SetCastShadows", created.CastShadows == true)

    local profile, profilePath = FindIESProfile()
    if profile then
        if Call(light, "SetIESTexture", profile) then
            Log("IES profile applied: %s", profilePath)
        end
    else
        Log("IES profile not available - plain cone")
    end

    Log("runtime spot light created: %s", Name(light))
    return light
end

-- Returns light, wasJustCreated.
local function GetOrCreateLight(pawn)
    local pawnAddress = Address(pawn)
    local cached = State.Created
    if IsValid(cached) and pawnAddress ~= nil and State.CreatedOwner == pawnAddress then
        local ok, owner = Call(cached, "GetOwner")
        if ok and IsValid(owner) and Address(owner) == pawnAddress then
            return cached, false
        end
    end

    State.Created = nil
    State.CreatedOwner = nil

    local light = CreateLight(pawn)
    if not light then
        return nil, false
    end
    State.Created = light
    State.CreatedOwner = pawnAddress
    return light, true
end

------------------------------------------------------------------------------------------
-- Actions (always executed on the game thread)
------------------------------------------------------------------------------------------
local function ToggleFlashlight()
    local pawn = GetPawn()
    if not pawn then
        Log("F: no player pawn yet (menu or loading) - nothing to do")
        return
    end

    if Config.Mode ~= "created" then
        local gameLight = GetGameFlashlight(pawn)
        if gameLight then
            local turnOn = not IsLightOn(gameLight)
            local confirmed = SetGameFlashlight(pawn, gameLight, turnOn)
            Log("flashlight %s (game light '%s')%s", turnOn and "ON" or "OFF", GAME_LIGHT,
                confirmed and "" or " - WARNING: the light did not report the new state")
            return
        end
        if Config.Mode == "game" then
            Log("F: '%s' not found on %s and Mode is 'game' - nothing to do", GAME_LIGHT, Name(pawn))
            return
        end
        Log("'%s' not found on %s - using a runtime spot light", GAME_LIGHT, Name(pawn))
    end

    local light, justCreated = GetOrCreateLight(pawn)
    if not light then
        Log("F: no flashlight available")
        return
    end
    local turnOn = justCreated or not IsLightOn(light)
    Call(light, "SetVisibility", turnOn, false)
    Log("flashlight %s (runtime spot light)", turnOn and "ON" or "OFF")
end

local function ToggleFpsCap()
    local library = UEHelpers.GetKismetSystemLibrary()
    if not IsValid(library) then
        Log("F8: KismetSystemLibrary not found")
        return
    end

    local controller = GetController()
    local context = controller
    if not context then
        local ok, world = pcall(UEHelpers.GetWorldContextObject)
        if ok and IsValid(world) then
            context = world
        end
    end
    if not context then
        Log("F8: no world yet - try again in a moment")
        return
    end

    local target = 0
    if not State.FpsCapped then
        target = math.tointeger(Config.FpsCap) or 60
    end
    local command = string.format("t.MaxFPS %d", target)
    if Call(library, "ExecuteConsoleCommand", context, command, controller) then
        State.FpsCapped = not State.FpsCapped
        if State.FpsCapped then
            Log("FPS cap ON: %s", command)
        else
            Log("FPS cap OFF: %s (unlimited)", command)
        end
    end
end

------------------------------------------------------------------------------------------
-- Key binds
------------------------------------------------------------------------------------------
local function OnGameThread(label, action)
    return function()
        local okQueue, errQueue = pcall(ExecuteInGameThread, function()
            local ok, err = pcall(action)
            if not ok then
                Log("%s failed: %s", label, tostring(err))
            end
        end)
        if not okQueue then
            Log("%s: could not reach the game thread: %s", label, tostring(errQueue))
        end
    end
end

-- Seconds of real time. os.clock() is the C runtime's clock(), which in the Microsoft runtime
-- UE4SS is built with counts wall-clock time since the process started (not CPU time).
local function Now()
    return os.clock()
end

-- Wraps 'handler' so that a call arriving less than 'milliseconds' after the last accepted call
-- is dropped. A dropped call does not restart the window. 0 or nil returns 'handler' unchanged.
local function Debounce(label, milliseconds, handler)
    local window = Num(milliseconds, 0.0) / 1000.0
    if window <= 0.0 then
        return handler
    end
    local last = nil
    return function(...)
        local now = Now()
        if last ~= nil and now >= last and (now - last) < window then
            Log("%s: repeated key press ignored (%.0f ms after the last one, debounce %.0f ms)",
                label, (now - last) * 1000.0, window * 1000.0)
            return
        end
        last = now
        return handler(...)
    end
end

local MODIFIER_COMBOS = {
    {},
    { ModifierKey.SHIFT },
    { ModifierKey.CONTROL },
    { ModifierKey.ALT },
    { ModifierKey.SHIFT, ModifierKey.CONTROL },
    { ModifierKey.SHIFT, ModifierKey.ALT },
    { ModifierKey.CONTROL, ModifierKey.ALT },
    { ModifierKey.SHIFT, ModifierKey.CONTROL, ModifierKey.ALT },
}

-- All modifier combinations share one handler, so the debounce (if any) covers them together.
local function BindKey(key, label, action, debounceMs)
    local handler = Debounce(label, debounceMs, OnGameThread(label, action))
    local registered = 0
    for _, modifiers in ipairs(MODIFIER_COMBOS) do
        local ok, err
        if #modifiers == 0 then
            ok, err = pcall(RegisterKeyBind, key, handler)
        else
            ok, err = pcall(RegisterKeyBind, key, modifiers, handler)
        end
        if ok then
            registered = registered + 1
        else
            Log("%s: key bind not registered: %s", label, tostring(err))
        end
    end
    return registered
end

------------------------------------------------------------------------------------------
-- Entry point
------------------------------------------------------------------------------------------
local flashlightBinds = BindKey(Config.FlashlightKey, "flashlight (F)", ToggleFlashlight, Config.FlashlightDebounceMs)
local fpsBinds = BindKey(Config.FpsKey, "FPS cap (F8)", ToggleFpsCap)

-- Log every new player pawn so UE4SS.log shows what the mod will work with.
local okHook, errHook = pcall(RegisterHook, "/Script/Engine.PlayerController:ClientRestart", function(_, NewPawn)
    local ok, err = pcall(function()
        local pawn = NewPawn:get()
        if not IsValid(pawn) then
            Log("player restarted without a pawn")
            return
        end
        Log("player pawn: %s | '%s': %s | '%s' event: %s", Name(pawn),
            GAME_LIGHT, GetGameFlashlight(pawn) and "found" or "missing",
            GAME_EVENT, HasFunction(pawn, GAME_EVENT) and "found" or "missing")
    end)
    if not ok then
        Log("pawn hook failed: %s", tostring(err))
    end
end)
if not okHook then
    Log("ClientRestart hook not registered: %s", tostring(errHook))
end

Log("loaded: F = flashlight (%d binds, debounce %.0f ms), F8 = FPS cap %d / unlimited (%d binds), mode = %s",
    flashlightBinds, Num(Config.FlashlightDebounceMs, 0.0), math.tointeger(Config.FpsCap) or 60, fpsBinds,
    tostring(Config.Mode))
