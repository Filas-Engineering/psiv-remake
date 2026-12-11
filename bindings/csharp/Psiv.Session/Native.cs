using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;

namespace Psiv.Session.Interop;

// Mirrors of the structs in bindings/c/psiv_session.h, field for field. Every pointer is an IntPtr into
// session-owned memory that the next MUTATES call frees, so GameSession copies out of these at once.
// NativeLayoutTests checks each size against psiv_sizeof.

[StructLayout(LayoutKind.Sequential)]
public struct PsivErrorNative { public int Status; public IntPtr Key; public int ParamCount; public IntPtr Params; public IntPtr Text; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivSessionOptions
{
	public uint StructSize;
	public IntPtr DataDir;
	public IntPtr CoreDataDir;
	public IntPtr SaveDir;
	public ulong Seed;
	public int EncounterMode;
	public int Presentation;
	public int WallClock;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivGameInfo
{
	public IntPtr Title;
	public IntPtr GameBuild;
	public int RulesVersion, TickMs, RoundMs, ManualSlots, AutosaveSlots, ItemCap, MoneyCap, LanguageCount;
	public IntPtr Languages, TitleMusic, VictoryMusic, DefeatMusic;
	public int MagicDefense;
	public int AffinityDivisor;
	public int FlashDefault, FlashOriginal;
	public int PartyTalkAmbient, MusicFadeMs;
	public int CellPixels;
	public int Autosave, BagSlots, BagSingle;
	public int MapLoadHoldMs, MapLoadHoldOnLoad;
	public int SubCellMoves;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivOptionLevel { public IntPtr Id, LabelKey, Label; public int Value; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivOptionLevels { public IntPtr Levels; public int Count, Current, DefaultIndex, Declared; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivProfile
{
	public int TextSpeed, AutoAdvance, ShowShippedNames;
	public IntPtr TextLanguage;
	public int TextSizePercent, BattleSpeed, AmbientTalk, ReducedFlash, MusicVolume, AmbientVolume, EffectsVolume;
	public int AlwaysRun;
	public int Flashing, FlashNoticeSeen;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivSettings { public IntPtr Difficulty; public int RewardMultiplier; public IntPtr AutoMacro; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivDifficulty { public IntPtr Id, Name, Description; public int RewardPercent; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivSaveSummary
{
	public IntPtr Slot, Area;
	public long PlayTimeMs;
	public int PartyCount;
	public IntPtr Party, Difficulty;
	public long WriteTime;
	public ulong Sequence;
	public int Autosave, Damaged;
	public IntPtr Error;
	public int Dev;
	public int Newest;
	public int Money;
	public int MemberCount;
	public IntPtr Members;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivSaveMember
{
	public IntPtr Id;
	public int Level, Hp, MaxHp, Tp, MaxTp, StatusCount;
	public IntPtr Statuses;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivWorldInfo
{
	public int Mode, MenuKind, Money;
	public long PlayTimeMs;
	public int AutosaveCount, GameOver, CanRetry, PlayerControl, Dev, Encounters, BagUsed;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivFieldInfo
{
	public IntPtr AreaId, AreaName;
	public int AreaKind, EncounterMode, Width, Height, StepMs, LeaderX, LeaderY, Facing, PlayerControl, GraceMs;
	public IntPtr Music, Region, Aboard;
	public int LeaderStepMs;
	public IntPtr ShipPort;
	public int RunStepMs;
	public int StepProgressMs, ConveyorStepMs, ConveyorProgressMs, StepMask;
	public int AnnounceArrival;
	public long LeaderStepUs, RunStepUs, StepProgressUs, ConveyorStepUs, ConveyorProgressUs;
	public IntPtr ExitSound;
	public long NextTickUs, StepLandsInUs, RunStepLandsInUs;
	public IntPtr RidingPlatform, AreaNameKey;
	public int LoadHoldMs;
	public int Guest, GuestX, GuestY, GuestFacing;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivEnemy { public int Id; public IntPtr Encounter, Zone; public int X, Y, Facing, State; public IntPtr Actor; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivMarker { public IntPtr Name; public int X, Y; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivExit { public int X, Y; public IntPtr ToArea, ToMarker; public int Open, ClosedTile; public IntPtr Sound; public int Fires; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivFollower { public IntPtr Id; public int X, Y; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivTalkLine { public IntPtr Speaker, SpeakerName, TextId, Text; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivInteractTarget { public int Kind; public IntPtr Id; public int X, Y, Facing, Ready, Across; public IntPtr Keeper; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivPendingFind { public IntPtr Id; public int Equipment; public IntPtr ChestFlag; public PsivInventoryEntry Entry; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivFieldInput { public int Direction, Running, GuestDirection; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivActor
{
	public IntPtr Id, Name;
	public int X, Y, Facing, Visible, Scripted, Solid, Vanish;
	public IntPtr Animation;
	public int AnimationMs, AnimationTotalMs, Removal;
	public IntPtr SpriteEnemy, Look;
	public int Wanders;
	public int Patrols, OnPath, HomeX, HomeY, PathX, PathY, FootprintW, FootprintH;
	public int NudgeX, NudgeY;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivPlatform
{
	public IntPtr Id;
	public int Mode, FromX, FromY, ToX, ToY, X, Y, PixelX, PixelY, End, PauseMs, Carrying;
	public long PositionUs, RunUs;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivBattleKeys
{
	public int MessageCount;
	public IntPtr Messages;
	public int NoticeCount;
	public IntPtr Notices;
	public int CancelReasonCount;
	public IntPtr CancelReasons;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivRouteCell { public int X, Y; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivAnimation { public IntPtr Id; public double Seconds; public int Standard, End; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivPoint { public int Kind; public IntPtr Id; public int X, Y; public IntPtr Event; public int Active, Cost, ShopKind, Direction; public IntPtr Keeper, ChestKind; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivVehicle { public IntPtr Id, Name; public int X, Y, Facing, Aboard; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivEventPosition { public IntPtr Event, File; public int Line; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivCreditsEntry { public int Kind; public IntPtr Key, Text; public int Gap, PauseMs; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivCreditsInfo { public IntPtr Id, Music; public int EntryCount, Shown; public long ElapsedMs, TotalMs; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivZone
{
	public IntPtr Id;
	public int FromX, FromY, ToX, ToY, EntryCount;
	public IntPtr Encounters, Weights;
	public int SpawnCount;
	public IntPtr Spawns;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivTravelDestination { public IntPtr Id, Area, AreaName, Region; public int X, Y; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivLine { public IntPtr SpeakerId, SpeakerName, TextId, Text, Portrait, Display; public int AutoAdvance; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivChoice { public IntPtr Prompt; public int YesNo, OptionCount; public IntPtr Options, Header, HeaderId; public int Keep; public IntPtr States; public int Picked, Back; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivAction
{
	public ulong Handle;
	public int Phase, Type;
	public IntPtr Subject, Target, Slot;
	public int HasPosition;
	public double X, Y, Z, Seconds, Speed, Strength;
	public int Loop, Instant;
	public IntPtr Description;
	public double Duration;
	public int WaypointCount;
	public IntPtr Waypoints;
	public int Pathfind;
	public IntPtr Facing;
	public int RouteCount;
	public IntPtr Route;
	public int FadeMs;
	public int HasOffset;
	public double OffsetX, OffsetY, OffsetZ;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivSceneCamera { public int Held, X, Y, Ms, TotalMs, NudgeX, NudgeY; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivCamera { public IntPtr Id; public int Target; public IntPtr Area, Marker, Follow; public double Zoom; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivNotice { public int Kind; public IntPtr Key; public int ParamCount; public IntPtr Params; public IntPtr Text; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivActiveStatus { public IntPtr Id, Name; public int Remaining; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivCombatant
{
	public int Index;
	public IntPtr Id, Name, Label;
	public int Side;
	public IntPtr Group;
	public int Hp, MaxHp, Tp, MaxTp, Alive, Defending, StatusCount;
	public IntPtr Statuses;
	public int CommandKind;
	public IntPtr CommandId;
	public int CommandTarget, Flying, Position, Level;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivBattleInfo
{
	public int Live;
	public IntPtr Encounter;
	public int Source, Round, PartyCount, CombatantCount, Outcome, EscapeAllowed, AutoActive, PartyActsNextRound, GameOver;
	public IntPtr Music, Vehicle;
	public int FormationSize;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivBattleOption { public IntPtr Id, Name; public int Command, AbilityKind, Targeting, Cost, Uses, Unusable, MaxUses; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivMacroStepResult { public IntPtr Member; public int Actor, Status, Issue, CommandKind; public IntPtr CommandId; public int CommandTarget; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivItemCount { public IntPtr Id; public int Count; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivRecordedCommand { public int Actor, Kind; public IntPtr Id; public int Target; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivBattleEvent
{
	public int Type, Round, Actor, Target, PreviousTarget;
	public IntPtr Ability, Combo, Status, Message;
	public int ParamCount;
	public IntPtr Params, Text;
	public int Amount, Hp, Duration, Command, Element, Effectiveness, Stat, Cancel, StatusEnd, Outcome, Resource, Opening, Succeeded, GameOver, Experience, Currency, ItemCount;
	public IntPtr Items, Macro;
	public int ParticipantCount;
	public IntPtr Participants;
	public int OrderCount;
	public IntPtr Order;
	public int IdCount;
	public IntPtr Ids, Groups;
	public int PartyCount, EscapeAllowed, DefeatHasBranch, VehicleBattle, CommandCount;
	public IntPtr Commands;
	public int Rolled;
}

[InlineArray(Native.SlotCount)]
public struct PsivSlotPointers { private IntPtr _first; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivMember
{
	public IntPtr Id, Name;
	public int InLineup, Level, Experience, Hp, MaxHp, Tp, MaxTp, Strength, Mental, Agility, Dexterity, Defense, StatusCount;
	public IntPtr Statuses;
	public PsivSlotPointers Equipment;
	public PsivSlotPointers EquipmentNames;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivAbilityInfo { public IntPtr Id, Name; public int Kind, Targeting, Cost, Field, Uses, MaxUses, Travel; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivMacroStep
{
	public IntPtr Member, MemberName;
	public int CommandKind;
	public IntPtr Id, IdName;
	public int TargetKind;
	public IntPtr TargetMember, TargetMemberName;
	public int TargetEnemy, Issue, Piece;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivMacro { public IntPtr Name; public int StepCount; public IntPtr Steps; public int OnTrouble, RecoverWho, Unnamed, Policy; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivMacroStepCheck { public IntPtr Member; public int Actor, Issue; public IntPtr Status, RefusalKey, RefusalText; public int Ok; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivMacroTroubleReport
{
	public int Holds, Mode;
	public IntPtr Fallen;
	public int FallenCount;
	public IntPtr TroubledSteps;
	public int TroubledStepCount;
	public IntPtr TroubledMembers;
	public int TroubledMemberCount;
	public IntPtr Recovered;
	public int RecoveredCount;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivStatBonus { public int MaxHp, MaxTp, Strength, Mental, Agility, Dexterity, Defense, Critical, Evasion, MagicDefense, Attack; }

[InlineArray(Native.SlotCount)]
public struct PsivSlotBonuses { private PsivStatBonus _first; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivAffinity { public int Element, Percent; public IntPtr Id, Name; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivElementInfo { public int Index; public IntPtr Id, Name; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivStatusResist { public IntPtr Id, Name; public int Percent; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivProfileRow { public IntPtr Key, KeyText; public int KeyNumber; public IntPtr Value, ValueText; public int ValueNumber; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivMemberDetail
{
	public IntPtr Id;
	public int ExperienceToNext, Critical, Evasion, AttackElement;
	public PsivSlotBonuses EquipmentBonus;
	public int AffinityCount;
	public IntPtr Affinities;
	public int StatusResistCount;
	public IntPtr StatusResists;
	public int MagicDefense;
	public int ProfileCount;
	public IntPtr Profile;
	public int Attack;
	public PsivStatBonus BaseStats;
	public int ExperienceForLevel, TotalExperience, CreatureKind, Vulnerable;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivCombatView
{
	public PsivStatBonus Stats;
	public IntPtr BasicAttack, BasicAttackName;
	public int AttackElement, AbilityCount;
	public IntPtr Abilities, AbilityNames;
	public int StatusResistCount;
	public IntPtr StatusResists;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivEquipPreview
{
	public IntPtr Member, Piece, PieceName;
	public int Slot;
	public IntPtr Category;
	public PsivStatBonus Bonus;
	public int Element;
	public IntPtr Attack, AttackName;
	public int GrantedCount;
	public IntPtr Granted, GrantedNames;
	public int PieceResistCount;
	public IntPtr PieceResists, Replaces, ReplacesName;
	public int CanWear;
	public IntPtr RefusalKey, RefusalText;
	public int WearerCount;
	public IntPtr Wearers, WearerNames;
	public PsivCombatView Before, After;
	public int Position;
	public IntPtr AlsoReplaces, AlsoReplacesName;
	public int Hands;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivComboEntry
{
	public IntPtr Recipe, Result, ResultName;
	public long PlayTimeMs;
	public int ParticipantCount;
	public IntPtr Participants, ParticipantNames;
	public int AbilityCount;
	public IntPtr Abilities, AbilityNames;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivInventoryEntry { public IntPtr Id, Name; public int Count, Equipment, Field, TargetingOrSlot, Price, Travel; public IntPtr CallsVehicle; public int Hands, Discardable; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivShopInfo { public IntPtr Id; public int SellPercent, StockCount; public IntPtr Stock; public int Kind; public IntPtr Voice, NameKey, Name; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivInnInfo { public IntPtr Id; public int Cost; public IntPtr Voice; public int PerMember; public IntPtr NameKey, Name; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivJob { public IntPtr Id, Title; public int State; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivQuestLog { public IntPtr Objective; public int JobCount; public IntPtr Jobs; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivCodexEntry { public IntPtr Id, Title, Text; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivGlossaryEntry { public IntPtr Id, Restored, Shipped; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivProblem { public IntPtr File; public int Line; public IntPtr Entry, Key; public int ParamCount; public IntPtr Params, Text; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivLevelStep { public int Level, MaxHp, MaxTp, Strength, Mental, Agility, Dexterity, LearnedCount; public IntPtr Learned; }
public struct PsivLevelUp { public IntPtr Member, Name; public int Level, LearnedCount; public IntPtr Learned; public int StepCount; public IntPtr Steps; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivBattleResult
{
	public IntPtr Encounter;
	public int Source, Outcome, GameOver, Experience, Money, DropCount;
	public IntPtr Drops;
	public int LevelUpCount;
	public IntPtr LevelUps;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivAutoRound { public int NoticeCount; public IntPtr Notices; public int EventCount; public IntPtr Events; public PsivMacroTroubleReport Trouble; }

[StructLayout(LayoutKind.Sequential)]
public struct PsivAutoBattle
{
	public IntPtr RefusalKey;
	public int RefusalParamCount;
	public IntPtr RefusalParams, RefusalText;
	public int RoundCount;
	public IntPtr Rounds;
	public int Ended;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivPacingArea
{
	public IntPtr Area;
	public int Visits, Battles, Steps;
	public long FieldMs, BattleMs, EventMs;
	public int Experience, Money, GapCount;
	public IntPtr GapMs, GapSteps;
}

[StructLayout(LayoutKind.Sequential)]
public struct PsivPacingBoss { public IntPtr Flag, Encounter, Area; public int AverageLevelX100; public long DungeonMs; }

public static unsafe partial class Native
{
	public const string Library = "psiv_session";
	public const uint AbiVersion = 31;
	// PSIV_SLOT_COUNT: the places a member wears equipment, which the member structs index by psiv_equip_slot.
	public const int SlotCount = 7;

	[LibraryImport(Library, EntryPoint = "psiv_abi_version")] public static partial uint AbiVersionOf();
	[LibraryImport(Library, EntryPoint = "psiv_version")] public static partial IntPtr Version();
	[LibraryImport(Library, EntryPoint = "psiv_capabilities")] public static partial IntPtr Capabilities();
	[LibraryImport(Library, EntryPoint = "psiv_sizeof", StringMarshalling = StringMarshalling.Utf8)] public static partial uint SizeOf(string name);
	[LibraryImport(Library, EntryPoint = "psiv_name_of")] public static partial IntPtr NameOf(int kind, int value);
	[LibraryImport(Library, EntryPoint = "psiv_parse_name", StringMarshalling = StringMarshalling.Utf8)] public static partial int ParseName(int kind, string text, out int value);
	[LibraryImport(Library, EntryPoint = "psiv_data_problems")] public static partial int DataProblems(out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_last_error")] public static partial int LastError(SessionHandle session, out PsivErrorNative error);
	[LibraryImport(Library, EntryPoint = "psiv_last_error")] public static partial int LastErrorRaw(IntPtr session, out PsivErrorNative error);

	[LibraryImport(Library, EntryPoint = "psiv_session_options_init")] public static partial void SessionOptionsInit(ref PsivSessionOptions options);
	[LibraryImport(Library, EntryPoint = "psiv_session_create")] public static partial int SessionCreate(in PsivSessionOptions options, out IntPtr session);
	[LibraryImport(Library, EntryPoint = "psiv_session_destroy")] public static partial void SessionDestroy(IntPtr session);
	[LibraryImport(Library, EntryPoint = "psiv_game_info_get")] public static partial int GameInfoGet(SessionHandle s, out PsivGameInfo info);

	[LibraryImport(Library, EntryPoint = "psiv_profile_get")] public static partial int ProfileGet(SessionHandle s, out PsivProfile profile);
	[LibraryImport(Library, EntryPoint = "psiv_profile_set")] public static partial int ProfileSet(SessionHandle s, in PsivProfile profile);
	[LibraryImport(Library, EntryPoint = "psiv_profile_set_value", StringMarshalling = StringMarshalling.Utf8)] public static partial int ProfileSetValue(SessionHandle s, string key, string value);
	[LibraryImport(Library, EntryPoint = "psiv_option_levels_get")] public static partial int OptionLevelsGet(SessionHandle s, int setting, out PsivOptionLevels levels);
	[LibraryImport(Library, EntryPoint = "psiv_option_level_set")] public static partial int OptionLevelSet(SessionHandle s, int setting, int index);
	[LibraryImport(Library, EntryPoint = "psiv_settings_get")] public static partial int SettingsGet(SessionHandle s, out PsivSettings settings);
	[LibraryImport(Library, EntryPoint = "psiv_settings_set", StringMarshalling = StringMarshalling.Utf8)] public static partial int SettingsSet(SessionHandle s, string difficulty, int reward);
	[LibraryImport(Library, EntryPoint = "psiv_difficulties")] public static partial int Difficulties(SessionHandle s, out IntPtr list, out int count, out int canChange);
	[LibraryImport(Library, EntryPoint = "psiv_settings_set_auto_macro", StringMarshalling = StringMarshalling.Utf8)] public static partial int SettingsSetAutoMacro(SessionHandle s, string? macro);
	[LibraryImport(Library, EntryPoint = "psiv_macros")] public static partial int Macros(SessionHandle s, out IntPtr names, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_macro_list")] public static partial int MacroList(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_macro_create", StringMarshalling = StringMarshalling.Utf8)] public static partial int MacroCreate(SessionHandle s, string name);
	[LibraryImport(Library, EntryPoint = "psiv_macro_rename", StringMarshalling = StringMarshalling.Utf8)] public static partial int MacroRename(SessionHandle s, string name, string newName);
	[LibraryImport(Library, EntryPoint = "psiv_macro_delete", StringMarshalling = StringMarshalling.Utf8)] public static partial int MacroDelete(SessionHandle s, string name);
	[LibraryImport(Library, EntryPoint = "psiv_macro_move", StringMarshalling = StringMarshalling.Utf8)] public static partial int MacroMove(SessionHandle s, string name, int position);
	[LibraryImport(Library, EntryPoint = "psiv_macro_set_step", StringMarshalling = StringMarshalling.Utf8)] public static partial int MacroSetStep(SessionHandle s, string macro, int index, string member, int commandKind, string? id, int targetKind, string? targetMember, int targetEnemy);
	[LibraryImport(Library, EntryPoint = "psiv_macro_set_piece_step", StringMarshalling = StringMarshalling.Utf8)] public static partial int MacroSetPieceStep(SessionHandle s, string macro, int index, string member, string piece, int targetKind, string? targetMember, int targetEnemy);
	[LibraryImport(Library, EntryPoint = "psiv_macro_remove_step", StringMarshalling = StringMarshalling.Utf8)] public static partial int MacroRemoveStep(SessionHandle s, string macro, int index);
	[LibraryImport(Library, EntryPoint = "psiv_macro_move_step", StringMarshalling = StringMarshalling.Utf8)] public static partial int MacroMoveStep(SessionHandle s, string macro, int from, int to);
	[LibraryImport(Library, EntryPoint = "psiv_macro_from_combo", StringMarshalling = StringMarshalling.Utf8)] public static partial int MacroFromCombo(SessionHandle s, string recipe, string name);
	[LibraryImport(Library, EntryPoint = "psiv_macro_set_options", StringMarshalling = StringMarshalling.Utf8)] public static partial int MacroSetOptions(SessionHandle s, string macro, int onTrouble, int recoverWho, int unnamed);
	[LibraryImport(Library, EntryPoint = "psiv_macro_set_policy", StringMarshalling = StringMarshalling.Utf8)] public static partial int MacroSetPolicy(SessionHandle s, string macro, int policy);

	[LibraryImport(Library, EntryPoint = "psiv_new_game")] public static partial int NewGame(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_continue_game")] public static partial int ContinueGame(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_load", StringMarshalling = StringMarshalling.Utf8)] public static partial int Load(SessionHandle s, string slot);
	[LibraryImport(Library, EntryPoint = "psiv_erase_save", StringMarshalling = StringMarshalling.Utf8)] public static partial int EraseSave(SessionHandle s, string slot);
	[LibraryImport(Library, EntryPoint = "psiv_retry_battle")] public static partial int RetryBattle(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_quit_to_title")] public static partial int QuitToTitle(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_save_manual", StringMarshalling = StringMarshalling.Utf8)] public static partial int SaveManual(SessionHandle s, string slot);
	[LibraryImport(Library, EntryPoint = "psiv_saves")] public static partial int Saves(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_mode_get")] public static partial int ModeGet(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_menu_kind_get")] public static partial int MenuKindGet(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_world_info_get")] public static partial int WorldInfoGet(SessionHandle s, out PsivWorldInfo info);
	[LibraryImport(Library, EntryPoint = "psiv_flag", StringMarshalling = StringMarshalling.Utf8)] public static partial int Flag(SessionHandle s, string name);

	[LibraryImport(Library, EntryPoint = "psiv_update")] public static partial int Update(SessionHandle s, int dtMs, int direction);
	[LibraryImport(Library, EntryPoint = "psiv_update_input")] public static partial int UpdateInput(SessionHandle s, int dtMs, in PsivFieldInput input);
	[LibraryImport(Library, EntryPoint = "psiv_guest_clear")] public static partial int GuestClear(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_guest_interact")] public static partial int GuestInteract(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_field_set_view")] public static partial int FieldSetView(SessionHandle s, int x, int y, int width, int height, int cell);
	[LibraryImport(Library, EntryPoint = "psiv_can_step")] public static partial int CanStep(SessionHandle s, int direction);
	[LibraryImport(Library, EntryPoint = "psiv_walk")] public static partial int Walk(SessionHandle s, int direction);
	[LibraryImport(Library, EntryPoint = "psiv_face")] public static partial int Face(SessionHandle s, int direction);
	[LibraryImport(Library, EntryPoint = "psiv_walk_to")] public static partial int WalkTo(SessionHandle s, int x, int y);
	[LibraryImport(Library, EntryPoint = "psiv_walk_step")] public static partial int WalkStep(SessionHandle s, out int status);
	[LibraryImport(Library, EntryPoint = "psiv_interact")] public static partial int Interact(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_interact_target_get")] public static partial int InteractTargetGet(SessionHandle s, out PsivInteractTarget target);
	[LibraryImport(Library, EntryPoint = "psiv_interact_at")] public static partial int InteractAt(SessionHandle s, int x, int y, out PsivInteractTarget target);
	[LibraryImport(Library, EntryPoint = "psiv_party_talk")] public static partial int PartyTalk(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_party_talk_lines")] public static partial int PartyTalkLines(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_board")] public static partial int Board(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_leave_vehicle")] public static partial int LeaveVehicle(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_field_vehicles")] public static partial int FieldVehicles(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_travel_destinations")] public static partial int TravelDestinations(SessionHandle s, int kind, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_travel", StringMarshalling = StringMarshalling.Utf8)]
	public static partial int Travel(SessionHandle s, int kind, string? destination, string? user, string? thing);
	[LibraryImport(Library, EntryPoint = "psiv_field_info_get")] public static partial int FieldInfoGet(SessionHandle s, out PsivFieldInfo info);
	[LibraryImport(Library, EntryPoint = "psiv_field_grid")] public static partial int FieldGrid(SessionHandle s, out IntPtr cells, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_field_rows")] public static partial int FieldRows(SessionHandle s, out IntPtr rows, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_field_enemies")] public static partial int FieldEnemies(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_field_markers")] public static partial int FieldMarkers(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_field_exits")] public static partial int FieldExits(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_field_points")] public static partial int FieldPoints(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_field_actors")] public static partial int FieldActors(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_actor_ids")] public static partial int ActorIds(SessionHandle s, out IntPtr ids, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_animations")] public static partial int Animations(SessionHandle s, out IntPtr list, out int count);

	[LibraryImport(Library, EntryPoint = "psiv_line_pending")] public static partial int LinePending(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_line_get")] public static partial int LineGet(SessionHandle s, out PsivLine line);
	[LibraryImport(Library, EntryPoint = "psiv_line_confirm")] public static partial int LineConfirm(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_choice_pending")] public static partial int ChoicePending(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_choice_get")] public static partial int ChoiceGet(SessionHandle s, out PsivChoice choice);
	[LibraryImport(Library, EntryPoint = "psiv_kept_choice_get")] public static partial int KeptChoiceGet(SessionHandle s, out PsivChoice choice);
	[LibraryImport(Library, EntryPoint = "psiv_choose")] public static partial int Choose(SessionHandle s, int index);
	[LibraryImport(Library, EntryPoint = "psiv_choose_back")] public static partial int ChooseBack(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_can_skip")] public static partial int CanSkip(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_event_next_output")] public static partial int EventNextOutput(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_event_walks_on")] public static partial int EventWalksOn(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_followers")] public static partial int Followers(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_skip")] public static partial int Skip(SessionHandle s);

	[LibraryImport(Library, EntryPoint = "psiv_cameras")] public static partial int Cameras(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_actions_poll")] public static partial int ActionsPoll(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_action_finish")] public static partial int ActionFinish(SessionHandle s, ulong handle);
	[LibraryImport(Library, EntryPoint = "psiv_actions_set_callback")] public static partial int ActionsSetCallback(SessionHandle s, delegate* unmanaged[Cdecl]<IntPtr, PsivAction*, void> callback, IntPtr user);
	[LibraryImport(Library, EntryPoint = "psiv_notices_drain")] public static partial int NoticesDrain(SessionHandle s, out IntPtr list, out int count);

	[LibraryImport(Library, EntryPoint = "psiv_battle_info_get")] public static partial int BattleInfoGet(SessionHandle s, out PsivBattleInfo info);
	[LibraryImport(Library, EntryPoint = "psiv_battle_combatants")] public static partial int BattleCombatants(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_battle_options")] public static partial int BattleOptions(SessionHandle s, int actor, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_battle_set_command", StringMarshalling = StringMarshalling.Utf8)] public static partial int BattleSetCommand(SessionHandle s, int actor, int kind, string? id, int target);
	[LibraryImport(Library, EntryPoint = "psiv_battle_apply_macro", StringMarshalling = StringMarshalling.Utf8)] public static partial int BattleApplyMacro(SessionHandle s, string macro, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_battle_apply_macro_fallback", StringMarshalling = StringMarshalling.Utf8)] public static partial int BattleApplyMacroFallback(SessionHandle s, string macro, int fallback, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_battle_start_auto")] public static partial int BattleStartAuto(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_battle_cancel_auto")] public static partial int BattleCancelAuto(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_battle_fill_from_auto")] public static partial int BattleFillFromAuto(SessionHandle s, out int filled);
	[LibraryImport(Library, EntryPoint = "psiv_battle_fill_from_policy")] public static partial int BattleFillFromPolicy(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_battle_fill_auto_round")] public static partial int BattleFillAutoRound(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_battle_set_auto_play_macro", StringMarshalling = StringMarshalling.Utf8)] public static partial int BattleSetAutoPlayMacro(SessionHandle s, string macro);
	[LibraryImport(Library, EntryPoint = "psiv_battle_set_auto_play_macro_trouble", StringMarshalling = StringMarshalling.Utf8)] public static partial int BattleSetAutoPlayMacroTrouble(SessionHandle s, string macro, int trouble);
	[LibraryImport(Library, EntryPoint = "psiv_battle_set_auto_play_macro_policy", StringMarshalling = StringMarshalling.Utf8)] public static partial int BattleSetAutoPlayMacroPolicy(SessionHandle s, string macro, int trouble, int policy);
	[LibraryImport(Library, EntryPoint = "psiv_battle_macro_check", StringMarshalling = StringMarshalling.Utf8)] public static partial int BattleMacroCheck(SessionHandle s, string macro, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_battle_macro_trouble", StringMarshalling = StringMarshalling.Utf8)] public static partial int BattleMacroTrouble(SessionHandle s, string? macro, out PsivMacroTroubleReport report);
	[LibraryImport(Library, EntryPoint = "psiv_battle_play")] public static partial int BattlePlay(SessionHandle s, int maxRounds, out PsivAutoBattle played);
	[LibraryImport(Library, EntryPoint = "psiv_battle_result_get")] public static partial int BattleResultGet(SessionHandle s, out PsivBattleResult result);
	[LibraryImport(Library, EntryPoint = "psiv_battle_dismiss")] public static partial int BattleDismiss(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_battle_record")] public static partial int BattleRecord(SessionHandle s, out IntPtr text);
	[LibraryImport(Library, EntryPoint = "psiv_battle_replay", StringMarshalling = StringMarshalling.Utf8)] public static partial int BattleReplay(SessionHandle s, string record, out IntPtr list, out int count, out IntPtr eventText);
	[LibraryImport(Library, EntryPoint = "psiv_battle_resolve_round")] public static partial int BattleResolveRound(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_battle_last_events")] public static partial int BattleLastEvents(SessionHandle s, out IntPtr list, out int count);

	[LibraryImport(Library, EntryPoint = "psiv_party")] public static partial int Party(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_member_abilities", StringMarshalling = StringMarshalling.Utf8)] public static partial int MemberAbilities(SessionHandle s, string member, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_party_swap")] public static partial int PartySwap(SessionHandle s, int a, int b);
	[LibraryImport(Library, EntryPoint = "psiv_member_detail_get", StringMarshalling = StringMarshalling.Utf8)] public static partial int MemberDetailGet(SessionHandle s, string member, out PsivMemberDetail detail);
	[LibraryImport(Library, EntryPoint = "psiv_equip_preview_get", StringMarshalling = StringMarshalling.Utf8)] public static partial int EquipPreviewGet(SessionHandle s, string member, string piece, out PsivEquipPreview preview);
	[LibraryImport(Library, EntryPoint = "psiv_equip_preview_at", StringMarshalling = StringMarshalling.Utf8)] public static partial int EquipPreviewAt(SessionHandle s, string member, string piece, int position, out PsivEquipPreview preview);
	[LibraryImport(Library, EntryPoint = "psiv_combo_log")] public static partial int ComboLog(SessionHandle s, out IntPtr list, out int count, out int total);
	[LibraryImport(Library, EntryPoint = "psiv_inventory")] public static partial int Inventory(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_inventory_sorted")] public static partial int InventorySorted(SessionHandle s, int order, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_shop_get")] public static partial int ShopGet(SessionHandle s, out PsivShopInfo info);
	[LibraryImport(Library, EntryPoint = "psiv_inn_get")] public static partial int InnGet(SessionHandle s, out PsivInnInfo info);
	[LibraryImport(Library, EntryPoint = "psiv_open_menu")] public static partial int OpenMenu(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_close_menu")] public static partial int CloseMenu(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_buy", StringMarshalling = StringMarshalling.Utf8)] public static partial int Buy(SessionHandle s, string id, int count);
	[LibraryImport(Library, EntryPoint = "psiv_sell", StringMarshalling = StringMarshalling.Utf8)] public static partial int Sell(SessionHandle s, string id, int count);
	[LibraryImport(Library, EntryPoint = "psiv_discard", StringMarshalling = StringMarshalling.Utf8)] public static partial int Discard(SessionHandle s, string id, int count);
	[LibraryImport(Library, EntryPoint = "psiv_pending_find_get")] public static partial int PendingFindGet(SessionHandle s, out PsivPendingFind find);
	[LibraryImport(Library, EntryPoint = "psiv_find_swap", StringMarshalling = StringMarshalling.Utf8)] public static partial int FindSwap(SessionHandle s, string bagThing);
	[LibraryImport(Library, EntryPoint = "psiv_find_use", StringMarshalling = StringMarshalling.Utf8)] public static partial int FindUse(SessionHandle s, string? member);
	[LibraryImport(Library, EntryPoint = "psiv_find_leave")] public static partial int FindLeave(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_find_use_bag", StringMarshalling = StringMarshalling.Utf8)] public static partial int FindUseBag(SessionHandle s, string bagItem, string? member);
	[LibraryImport(Library, EntryPoint = "psiv_rest")] public static partial int Rest(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_use_item", StringMarshalling = StringMarshalling.Utf8)] public static partial int UseItem(SessionHandle s, string item, string? member);
	[LibraryImport(Library, EntryPoint = "psiv_use_ability", StringMarshalling = StringMarshalling.Utf8)] public static partial int UseAbility(SessionHandle s, string user, string ability, string? member);
	[LibraryImport(Library, EntryPoint = "psiv_allies_out_of_reach", StringMarshalling = StringMarshalling.Utf8)] public static partial int AlliesOutOfReach(SessionHandle s, int kind, string id, string? user, out IntPtr ids, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_equip", StringMarshalling = StringMarshalling.Utf8)] public static partial int Equip(SessionHandle s, string member, string equipment);
	[LibraryImport(Library, EntryPoint = "psiv_equip_at", StringMarshalling = StringMarshalling.Utf8)] public static partial int EquipAt(SessionHandle s, string member, string equipment, int position);
	[LibraryImport(Library, EntryPoint = "psiv_unequip", StringMarshalling = StringMarshalling.Utf8)] public static partial int Unequip(SessionHandle s, string member, int slot);
	[LibraryImport(Library, EntryPoint = "psiv_name_entry_member")] public static partial IntPtr NameEntryMember(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_enter_name", StringMarshalling = StringMarshalling.Utf8)] public static partial int EnterName(SessionHandle s, string name);

	[LibraryImport(Library, EntryPoint = "psiv_quest_log_get")] public static partial int QuestLogGet(SessionHandle s, out PsivQuestLog log);
	[LibraryImport(Library, EntryPoint = "psiv_encyclopedia")] public static partial int Encyclopedia(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_glossary")] public static partial int Glossary(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_text_log")] public static partial int TextLog(SessionHandle s, out IntPtr pages, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_pacing_table")] public static partial int PacingTable(SessionHandle s, out IntPtr text);
	[LibraryImport(Library, EntryPoint = "psiv_pacing_areas")] public static partial int PacingAreas(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_pacing_bosses")] public static partial int PacingBosses(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_render", StringMarshalling = StringMarshalling.Utf8)] public static partial int Render(SessionHandle s, string key, IntPtr* parameters, int count, out IntPtr text);
	[LibraryImport(Library, EntryPoint = "psiv_format_text", StringMarshalling = StringMarshalling.Utf8)] public static partial int FormatText(SessionHandle s, string key, IntPtr* parameters, int count, out IntPtr text);
	[LibraryImport(Library, EntryPoint = "psiv_display_name", StringMarshalling = StringMarshalling.Utf8)] public static partial int DisplayName(SessionHandle s, string id, out IntPtr text);
	[LibraryImport(Library, EntryPoint = "psiv_string_text", StringMarshalling = StringMarshalling.Utf8)] public static partial int StringText(SessionHandle s, string id, out IntPtr text);
	[LibraryImport(Library, EntryPoint = "psiv_description", StringMarshalling = StringMarshalling.Utf8)] public static partial int Description(SessionHandle s, int kind, string id, out IntPtr text);

	[LibraryImport(Library, EntryPoint = "psiv_dev_ids")] public static partial int DevIds(SessionHandle s, int list, out IntPtr ids, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_dev_warp", StringMarshalling = StringMarshalling.Utf8)] public static partial int DevWarp(SessionHandle s, string area, string marker);
	[LibraryImport(Library, EntryPoint = "psiv_dev_warp_cell", StringMarshalling = StringMarshalling.Utf8)] public static partial int DevWarpCell(SessionHandle s, string area, int x, int y);
	[LibraryImport(Library, EntryPoint = "psiv_dev_set_flag", StringMarshalling = StringMarshalling.Utf8)] public static partial int DevSetFlag(SessionHandle s, string flag, int value);
	[LibraryImport(Library, EntryPoint = "psiv_dev_give", StringMarshalling = StringMarshalling.Utf8)] public static partial int DevGive(SessionHandle s, string id, int count);
	[LibraryImport(Library, EntryPoint = "psiv_dev_money")] public static partial int DevMoney(SessionHandle s, int amount);
	[LibraryImport(Library, EntryPoint = "psiv_dev_rest")] public static partial int DevRest(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_dev_set_level", StringMarshalling = StringMarshalling.Utf8)] public static partial int DevSetLevel(SessionHandle s, string member, int level);
	[LibraryImport(Library, EntryPoint = "psiv_dev_experience_to", StringMarshalling = StringMarshalling.Utf8)] public static partial int DevExperienceTo(SessionHandle s, string member, int level);
	[LibraryImport(Library, EntryPoint = "psiv_dev_battle", StringMarshalling = StringMarshalling.Utf8)] public static partial int DevBattle(SessionHandle s, string encounter);
	[LibraryImport(Library, EntryPoint = "psiv_dev_end_battle")] public static partial int DevEndBattle(SessionHandle s, int victory, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_dev_combo", StringMarshalling = StringMarshalling.Utf8)] public static partial int DevCombo(SessionHandle s, string recipe);
	[LibraryImport(Library, EntryPoint = "psiv_dev_vehicle", StringMarshalling = StringMarshalling.Utf8)] public static partial int DevVehicle(SessionHandle s, string vehicle, string area, string marker);
	[LibraryImport(Library, EntryPoint = "psiv_dev_vehicle_cell", StringMarshalling = StringMarshalling.Utf8)] public static partial int DevVehicleCell(SessionHandle s, string vehicle, string area, int x, int y);
	[LibraryImport(Library, EntryPoint = "psiv_dev_encounters")] public static partial int DevEncounters(SessionHandle s, int on);
	[LibraryImport(Library, EntryPoint = "psiv_dev_run_event", StringMarshalling = StringMarshalling.Utf8)] public static partial int DevRunEvent(SessionHandle s, string ev);
	[LibraryImport(Library, EntryPoint = "psiv_dev_mark")] public static partial int DevMark(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_event_position_get")] public static partial int EventPositionGet(SessionHandle s, out PsivEventPosition position);
	[LibraryImport(Library, EntryPoint = "psiv_background_events")] public static partial int BackgroundEvents(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_credits_info_get")] public static partial int CreditsInfoGet(SessionHandle s, out PsivCreditsInfo info);
	[LibraryImport(Library, EntryPoint = "psiv_credits_entries")] public static partial int CreditsEntries(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_pictures")] public static partial int Pictures(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_platforms")] public static partial int Platforms(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_can_load")] public static partial int CanLoad(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_battle_keys_get")] public static partial int BattleKeysGet(SessionHandle s, out PsivBattleKeys keys);
	[LibraryImport(Library, EntryPoint = "psiv_scene_camera_get")] public static partial int SceneCameraGet(SessionHandle s, out PsivSceneCamera camera);
	[LibraryImport(Library, EntryPoint = "psiv_field_zones")] public static partial int FieldZones(SessionHandle s, out IntPtr list, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_save_text")] public static partial int SaveText(SessionHandle s, out IntPtr text);
	[LibraryImport(Library, EntryPoint = "psiv_load_text", StringMarshalling = StringMarshalling.Utf8)] public static partial int LoadText(SessionHandle s, string text);
	[LibraryImport(Library, EntryPoint = "psiv_session_reload")] public static partial int SessionReload(SessionHandle s);
	[LibraryImport(Library, EntryPoint = "psiv_follower")] public static partial int Follower(SessionHandle s, out IntPtr actor);
	[LibraryImport(Library, EntryPoint = "psiv_character_kind", StringMarshalling = StringMarshalling.Utf8)] public static partial int CharacterKind(SessionHandle s, string character, out int kind);
	[LibraryImport(Library, EntryPoint = "psiv_vehicle_skill_uses", StringMarshalling = StringMarshalling.Utf8)] public static partial int VehicleSkillUses(SessionHandle s, string vehicle, string skill, out int uses);
	[LibraryImport(Library, EntryPoint = "psiv_clear_record_exists")] public static partial int ClearRecordExists(SessionHandle s, out int exists);
	[LibraryImport(Library, EntryPoint = "psiv_audio_ids")] public static partial int AudioIds(SessionHandle s, out IntPtr ids, out int count);
	[LibraryImport(Library, EntryPoint = "psiv_elements")] public static partial int Elements(SessionHandle s, out IntPtr elements, out int count);

	public static string Str(IntPtr p) => p == IntPtr.Zero ? "" : Marshal.PtrToStringUTF8(p) ?? "";

	public static string[] Strs(IntPtr p, int count)
	{
		var result = new string[count];
		for (int i = 0; i < count; i++)
		{
			result[i] = Str(((IntPtr*)p)[i]);
		}
		return result;
	}

	public static ReadOnlySpan<T> Span<T>(IntPtr p, int count) where T : unmanaged =>
		p == IntPtr.Zero || count <= 0 ? ReadOnlySpan<T>.Empty : new ReadOnlySpan<T>((void*)p, count);
}
