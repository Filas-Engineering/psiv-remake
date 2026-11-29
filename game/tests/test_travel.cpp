#include "test.h"

#include "game/save.h"
#include "game/session.h"

#include "rules/progression.h"

#include <algorithm>
#include <string>
#include <vector>

using namespace game;

namespace {

// Walks the leader to `goal` along the game's path walk, fighting any battle on the way with core's policy.
void walkTo(Session& s, Cell goal) {
	PathWalk walk = s.beginWalk(goal);
	for (int i = 0; i < 400; ++i) {
		const WalkStatus status = s.walkStep(walk);
		test::confirmLines(s);
		test::fightToTheEnd(s);
		if (status != WalkStatus::Walking && s.mode() == Mode::Field) {
			return;
		}
	}
}

// One step east at a time until the leader stands on `x`, fighting what comes; the vehicle battles seen are counted.
int driveEastTo(Session& s, int x) {
	int vehicleBattles = 0;
	for (int i = 0; i < 100 && s.world().position.x < x; ++i) {
		s.walk(Facing::East);
		if (s.mode() == Mode::Battle) {
			vehicleBattles += s.battle()->setup().flags.vehicleBattle ? 1 : 0;
			CHECK_EQ(s.battle()->setup().vehicle, std::string("reed_skimmer"));
			test::fightToTheEnd(s);
		}
	}
	return vehicleBattles;
}

// A party at the brine flats' mooring post that has just been given the skimmer.
Session& moored(Session& s) {
	test::placeParty(s, "brine_flats", "post_front", Facing::East);
	CHECK(s.interact().empty());
	test::confirmLines(s);
	CHECK(s.world().vehicles.count("reed_skimmer"));
	return s;
}

const VehicleView* findVehicle(const std::vector<VehicleView>& views, const std::string& id) {
	auto it = std::find_if(views.begin(), views.end(), [&](const VehicleView& v) { return v.id == id; });
	return it == views.end() ? nullptr : &*it;
}

}

TEST(theSkimmerIsGivenBoardedAndCrossesWater) {
	Session s(test::data(), SessionOptions());
	moored(s);
	CHECK(test::outputHas(s.drainOutput(), "The Reed Skimmer is yours to ride."));
	const std::vector<VehicleView> here = s.vehiclesHere();
	const VehicleView* skimmer = findVehicle(here, "reed_skimmer");
	CHECK(skimmer && skimmer->cell == (Cell{7, 4}) && !skimmer->aboard);

	// On foot the water stops the party and the moored skimmer is in the way.
	test::placeParty(s, "brine_flats", "mooring", Facing::East);
	s.world().position = {7, 3};
	CHECK_EQ(s.walk(Facing::East).key, std::string("game.refuse.blocked"));
	CHECK_EQ(s.walk(Facing::South).key, std::string("game.refuse.blocked"));

	s.world().position = {6, 4};
	CHECK(s.face(Facing::East).empty());
	CHECK(s.interact().empty());
	CHECK_EQ(s.world().aboard, std::string("reed_skimmer"));
	CHECK(s.world().position == (Cell{7, 4}));
	CHECK(s.riding() && s.riding()->speedPercent == 200);
	CHECK_EQ(s.interact().key, std::string("game.refuse.aboard"));

	// Aboard, the skimmer crosses the water twice as fast as walking, and battles on the way are vehicle battles.
	const std::int64_t before = s.world().playTimeMs;
	const int battles = driveEastTo(s, 19);
	CHECK(s.world().position == (Cell{19, 4}));
	CHECK(battles >= 1);
	if (battles == 0) {
		CHECK(s.world().playTimeMs - before == 12 * 125);
	}
	CHECK(s.world().vehicles.at("reed_skimmer").cell == (Cell{19, 4}));
	CHECK(s.world().vehicles.at("reed_skimmer").homeArea == "brine_flats" && s.world().vehicles.at("reed_skimmer").home == (Cell{7, 4}));
}

TEST(leavingNeedsDryGroundAndTheVehicleStaysWhereItWasLeft) {
	Session s(test::data(), SessionOptions());
	moored(s);
	test::placeParty(s, "brine_flats", "mooring", Facing::East);
	s.world().position = {6, 4};
	CHECK(s.interact().empty());
	// Out on the water every neighbor is water.
	s.world().position = {12, 4};
	s.world().vehicles["reed_skimmer"].cell = {12, 4};
	CHECK_EQ(s.leaveVehicle().key, std::string("game.refuse.nowhere_leave"));
	CHECK_EQ(s.world().aboard, std::string("reed_skimmer"));
	// At the islet's shore the faced cell comes first, then north, east, south, west.
	s.world().position = {18, 4};
	s.world().vehicles["reed_skimmer"].cell = {18, 4};
	CHECK(s.face(Facing::East).empty());
	CHECK(s.leaveVehicle().empty());
	CHECK(s.world().aboard.empty());
	CHECK(s.world().position == (Cell{19, 4}));
	CHECK(s.world().vehicles.at("reed_skimmer").cell == (Cell{18, 4}));
	CHECK_EQ(s.leaveVehicle().key, std::string("game.refuse.not_aboard"));
	// What was behind the water: the crate and the beacon that opens the ferry.
	walkTo(s, {21, 2});
	CHECK(s.face(Facing::North).empty());
	CHECK(s.interact().empty());
	CHECK_EQ(s.world().items.at("homing_shell"), 2);
	walkTo(s, {22, 4});
	CHECK(s.face(Facing::East).empty());
	CHECK(s.interact().empty());
	test::confirmLines(s);
	CHECK(s.world().flag("travel.isles_open"));
}

TEST(aVehicleWaitsOutsideTownsAndReturnsWhenLeftOutOfReach) {
	Session s(test::data(), SessionOptions());
	moored(s);
	test::placeParty(s, "brine_flats", "mooring", Facing::East);
	s.world().position = {6, 4};
	CHECK(s.interact().empty());
	// Driving through the exit into Saltgrass Market leaves the skimmer on the last cell before it.
	CHECK(s.face(Facing::West).empty());
	for (int i = 0; i < 10 && s.world().area == "brine_flats"; ++i) {
		s.walk(Facing::West);
		test::fightToTheEnd(s);
	}
	CHECK_EQ(s.world().area, std::string("saltgrass"));
	CHECK(s.world().aboard.empty());
	CHECK(test::outputHas(s.drainOutput(), "The Reed Skimmer waits outside."));
	CHECK(s.world().vehicles.at("reed_skimmer").area == "brine_flats" && s.world().vehicles.at("reed_skimmer").cell == (Cell{1, 4}));

	// A return to a town while aboard on open water leaves the skimmer out of reach, so it goes back to where it was
	// boarded (FLD-063).
	test::placeParty(s, "brine_flats", "mooring", Facing::East);
	s.world().vehicles["reed_skimmer"] = {"brine_flats", {13, 4}, Facing::East, "brine_flats", {7, 4}};
	s.world().aboard = "reed_skimmer";
	s.world().position = {13, 4};
	s.world().items["homing_shell"] = 1;
	CHECK(s.openMenu().empty());
	CHECK(s.travel(TravelKind::Town, "saltgrass", "", "homing_shell").empty());
	CHECK(s.world().aboard.empty());
	CHECK_EQ(s.world().area, std::string("saltgrass"));
	CHECK(test::outputHas(s.drainOutput(), "The Reed Skimmer drifts back to where you boarded it."));
	CHECK(s.world().vehicles.at("reed_skimmer").area == "brine_flats" && s.world().vehicles.at("reed_skimmer").cell == (Cell{7, 4}));
}

TEST(scriptsGivePlaceAndRemoveVehiclesAndTestForThem) {
	const GameData d = test::withScript("events/flats.ev", R"(event flats_mooring unskippable
	if vehicle reed_skimmer
		vehicle remove reed_skimmer
	else
		vehicle give reed_skimmer brine_flats mooring
	end
	if not vehicle reed_skimmer
		set travel.isles_open
	end
end
event flats_beacon unskippable
	if aboard reed_skimmer
		vehicle place reed_skimmer brine_flats islet_shore
	end
end
)");
	Session s(d, SessionOptions());
	test::placeParty(s, "brine_flats", "post_front", Facing::East);
	const int autosaves = s.autosaveCount();
	CHECK(s.interact().empty());
	CHECK(s.world().vehicles.count("reed_skimmer"));
	CHECK(!s.world().flag("travel.isles_open"));
	// Acquiring a vehicle is an autosave point (FLOW-050).
	CHECK_EQ(s.autosaveCount(), autosaves + 1);
	CHECK(s.interact().empty());
	CHECK(!s.world().vehicles.count("reed_skimmer"));
	CHECK(s.world().flag("travel.isles_open"));
}

// `vehicle off` sets the party down on the vehicle's cell and leaves the vehicle parked there; on foot it does nothing.
TEST(aScriptCanTakeThePartyOffItsVehicle) {
	const GameData d = test::withScript("events/flats.ev", R"(event flats_mooring unskippable
	vehicle give reed_skimmer brine_flats mooring
end
event flats_beacon unskippable
	vehicle off
end
)");
	Session s(d, SessionOptions());
	test::placeParty(s, "brine_flats", "post_front", Facing::East);
	CHECK(s.interact().empty());
	test::placeParty(s, "brine_flats", "beacon_front", Facing::East);
	s.world().vehicles["reed_skimmer"].cell = {21, 4};
	s.world().aboard = "reed_skimmer";
	s.world().position = {21, 4};
	CHECK(s.devRunEvent("flats_beacon").empty());
	CHECK(s.world().aboard.empty());
	CHECK(s.world().position == (Cell{21, 4}));
	CHECK(s.world().vehicles.at("reed_skimmer").area == "brine_flats" && s.world().vehicles.at("reed_skimmer").cell == (Cell{21, 4}));
	CHECK(s.devRunEvent("flats_beacon").empty());
	CHECK(s.world().aboard.empty());
}

TEST(vehicleStateRoundTripsThroughSavesAboardAndOnFoot) {
	Session s(test::data(), SessionOptions());
	moored(s);
	test::placeParty(s, "brine_flats", "mooring", Facing::East);
	s.world().position = {6, 4};
	CHECK(s.interact().empty());
	s.world().dungeonExitArea = "saltgrass";
	s.world().dungeonExitCell = {46, 12};
	for (bool aboard : {true, false}) {
		if (!aboard) {
			s.world().position = {18, 4};
			s.world().vehicles["reed_skimmer"].cell = {18, 4};
			CHECK(s.face(Facing::East).empty());
			CHECK(s.leaveVehicle().empty());
		}
		const SaveFile save = s.makeSave(false);
		const std::string text = serializeSave(save);
		CHECK(text.find("chunk travel 3 ") != std::string::npos);
		rules::Result<SaveFile> parsed = parseSave(text);
		std::string diff;
		CHECK(parsed.ok() && sameWorld(parsed.value->world, save.world, &diff));
		CHECK_EQ(diff, std::string(""));
		CHECK(parsed.ok() && parsed.value->world.aboard == (aboard ? "reed_skimmer" : ""));
		CHECK(parsed.ok() && serializeSave(*parsed.value) == text);
	}
	// A save that says the party rides a vehicle it does not have is refused.
	std::string bad = serializeSave(s.makeSave(false));
	bad.replace(bad.find("aboard -"), 8, "aboard XY");
	CHECK(!parseSave(bad).ok());
}

TEST(theFerryRunsBetweenOpenPorts) {
	Session s(test::data(), SessionOptions());
	test::placeParty(s, "saltgrass", "pier_front", Facing::North);
	CHECK_EQ(s.interact().key, std::string("game.refuse.port_closed"));
	CHECK(s.travelDestinations(TravelKind::Port).empty());
	s.world().flags["travel.isles_open"] = true;
	CHECK(s.interact().empty());
	CHECK(s.menuKind() == MenuKind::Port);
	CHECK(s.port() && s.port()->id == "saltgrass_pier");
	const std::vector<TravelDestination> to = s.travelDestinations(TravelKind::Port);
	CHECK(to.size() == 1 && to[0].id == "quay_pier" && to[0].area == "cinder_quay" && to[0].region == "isles");
	CHECK_EQ(s.travel(TravelKind::Port, "saltgrass_pier").key, std::string("game.refuse.no_destination"));
	CHECK(s.travel(TravelKind::Port, "quay_pier").empty());
	CHECK(s.mode() == Mode::Field);
	CHECK_EQ(s.world().area, std::string("cinder_quay"));
	CHECK(s.world().position == (Cell{6, 5}));
	CHECK_EQ(s.travel(TravelKind::Port, "saltgrass_pier").key, std::string("game.refuse.no_port"));
}

TEST(aReturnReachesVisitedTownsOfTheRegionOnly) {
	Session s(test::data(), SessionOptions());
	test::placeParty(s, "reed_path", "west_gate", Facing::East);
	s.world().items["homing_shell"] = 2;
	s.world().visitedAreas = {"tidewater", "reed_path", "saltgrass", "cinder_quay"};
	CHECK_EQ(s.travel(TravelKind::Town, "tidewater", "", "homing_shell").key, std::string("game.refuse.travel_menu_only"));
	CHECK(s.openMenu().empty());
	CHECK_EQ(s.useItem("homing_shell", "").key, std::string("game.refuse.travel_item"));
	std::vector<TravelDestination> towns = s.travelDestinations(TravelKind::Town);
	CHECK(towns.size() == 2 && towns[0].id == "saltgrass" && towns[1].id == "tidewater");
	CHECK_EQ(s.travel(TravelKind::Town, "cinder_quay", "", "homing_shell").key, std::string("game.refuse.no_destination"));
	CHECK_EQ(s.travel(TravelKind::Town, "tidewater", "", "tonic").key, std::string("game.refuse.not_travel"));
	CHECK_EQ(s.travel(TravelKind::Town, "tidewater", "", "waymark_chalk").key, std::string("game.refuse.not_travel"));
	CHECK(s.travel(TravelKind::Town, "tidewater", "", "homing_shell").empty());
	CHECK(s.mode() == Mode::Field);
	CHECK_EQ(s.world().area, std::string("tidewater"));
	CHECK(s.world().position == (Cell{3, 4}));
	CHECK_EQ(s.world().items.at("homing_shell"), 1);

	// In the isles the coast towns are out of reach, and the town the party stands in is no destination.
	test::placeParty(s, "cinder_quay", "pier_front", Facing::North);
	CHECK(s.openMenu().empty());
	CHECK(s.travelDestinations(TravelKind::Town).empty());
	CHECK_EQ(s.travel(TravelKind::Town, "saltgrass", "", "homing_shell").key, std::string("game.refuse.no_town"));
	CHECK(s.closeMenu().empty());
	test::placeParty(s, "ember_steps", "west_gate", Facing::East);
	CHECK(s.openMenu().empty());
	towns = s.travelDestinations(TravelKind::Town);
	CHECK(towns.size() == 1 && towns[0].id == "cinder_quay");

	// The technique costs its points; one the user has not learned is core's refusal.
	CHECK_EQ(s.travel(TravelKind::Town, "cinder_quay", "fighter", "homeward").key, std::string("field.not_known"));
}

TEST(leavingADungeonReturnsToWhereThePartyWentIn) {
	Session s(test::data(), SessionOptions());
	test::placeParty(s, "saltgrass", "east_gate", Facing::East);
	s.world().items["waymark_chalk"] = 1;
	s.world().items["homing_shell"] = 1;
	CHECK(s.walk(Facing::East).empty());
	test::fightToTheEnd(s);
	test::confirmLines(s);
	CHECK_EQ(s.world().area, std::string("kiln_upper"));
	CHECK(s.world().dungeonExitArea == "saltgrass" && s.world().dungeonExitCell == (Cell{46, 12}));
	if (s.mode() == Mode::Event) {
		s.skip();
		test::confirmLines(s);
	}
	CHECK(s.openMenu().empty());
	CHECK_EQ(s.travel(TravelKind::Town, "tidewater", "", "homing_shell").key, std::string("game.refuse.in_dungeon"));
	const std::vector<TravelDestination> out = s.travelDestinations(TravelKind::DungeonExit);
	CHECK(out.size() == 1 && out[0].area == "saltgrass" && out[0].cell == (Cell{46, 12}));
	CHECK(s.travel(TravelKind::DungeonExit, "", "", "waymark_chalk").empty());
	CHECK_EQ(s.world().area, std::string("saltgrass"));
	CHECK(s.world().position == (Cell{46, 12}));
	CHECK(!s.world().items.count("waymark_chalk"));
	CHECK(s.world().dungeonExitArea.empty());
	CHECK(s.openMenu().empty());
	CHECK_EQ(s.travel(TravelKind::DungeonExit, "", "", "homing_shell").key, std::string("game.refuse.not_travel"));
	s.world().items["waymark_chalk"] = 1;
	CHECK_EQ(s.travel(TravelKind::DungeonExit, "", "", "waymark_chalk").key, std::string("game.refuse.not_dungeon"));

	// The mystic learns Homeward at level 9 and pays its points.
	s.world().lineup = {"fighter", "mystic"};
	s.world().roster.push_back(rules::makePartyMember(test::data().db, *test::data().db.character("mystic"), 9));
	const int tp = s.world().member("mystic")->tp;
	CHECK(s.travel(TravelKind::Town, "tidewater", "mystic", "homeward").empty());
	CHECK_EQ(s.world().member("mystic")->tp, tp - 8);
	CHECK_EQ(s.world().area, std::string("tidewater"));
}

// R101: a dungeon area's `dungeon_exit` names the way out, with a facing, over where the party stood before going in;
// a dungeon area without one keeps that rule, and one reached by a warp from nowhere outside has none.
TEST(aDungeonsOwnWayOutWinsOverWhereThePartyWentIn) {
	GameData d = test::data();
	DungeonExitTarget way;
	way.area = "tidewater";
	way.marker = "inn_front";
	way.facing = Facing::North;
	d.areas.at("kiln_upper").dungeonExit = way;
	Session s(d, SessionOptions());
	test::placeParty(s, "saltgrass", "east_gate", Facing::East);
	s.world().items["waymark_chalk"] = 2;
	CHECK(s.walk(Facing::East).empty());
	test::fightToTheEnd(s);
	test::confirmLines(s);
	CHECK_EQ(s.world().area, std::string("kiln_upper"));
	CHECK(s.world().dungeonExitArea == "saltgrass");
	if (s.mode() == Mode::Event) {
		s.skip();
		test::confirmLines(s);
	}
	CHECK(s.openMenu().empty());
	const std::vector<TravelDestination> out = s.travelDestinations(TravelKind::DungeonExit);
	CHECK(out.size() == 1 && out[0].area == "tidewater" && out[0].cell == (Cell{3, 6}));
	CHECK(s.travel(TravelKind::DungeonExit, "", "", "waymark_chalk").empty());
	CHECK_EQ(s.world().area, std::string("tidewater"));
	CHECK(s.world().position == (Cell{3, 6}));
	CHECK(s.world().facing == Facing::North);
	CHECK(s.world().dungeonExitArea.empty());

	// Placed in the lower kiln with no way in recorded and no way out named, the chalk finds nowhere to go.
	test::placeParty(s, "kiln_lower", "up_stair", Facing::West);
	CHECK(s.travelDestinations(TravelKind::DungeonExit).empty());
	CHECK(s.openMenu().empty());
	CHECK_EQ(s.travel(TravelKind::DungeonExit, "", "", "waymark_chalk").key, std::string("game.refuse.no_way_out"));
	// Named by a cell without a facing, the way out keeps the facing the party had.
	way.marker.clear();
	way.at = {4, 4};
	way.facing.reset();
	d.areas.at("kiln_lower").dungeonExit = way;
	CHECK(s.travel(TravelKind::DungeonExit, "", "", "waymark_chalk").empty());
	CHECK(s.world().area == "tidewater" && s.world().position == (Cell{4, 4}) && s.world().facing == Facing::West);
}

// A dungeon's `dungeon_exit` may lead into another dungeon area; game.json dungeon_exit_fallback false leaves a dungeon
// without one no way out; an area's `town_travel` false refuses town travel there.
TEST(theWaysOutCanFollowTheDataAlone) {
	GameData d = test::data();
	DungeonExitTarget way;
	way.area = "kiln_lower";
	way.marker = "up_stair";
	d.areas.at("kiln_upper").dungeonExit = way;
	d.config.dungeonExitFallback = false;
	d.areas.at("tidewater").townTravel = false;
	Session s(d, SessionOptions());
	test::placeParty(s, "saltgrass", "east_gate", Facing::East);
	s.world().items["waymark_chalk"] = 2;
	s.world().items["homing_shell"] = 1;
	CHECK(s.walk(Facing::East).empty());
	test::fightToTheEnd(s);
	test::confirmLines(s);
	CHECK_EQ(s.world().area, std::string("kiln_upper"));
	if (s.mode() == Mode::Event) {
		s.skip();
		test::confirmLines(s);
	}
	CHECK(s.openMenu().empty());
	CHECK(s.travel(TravelKind::DungeonExit, "", "", "waymark_chalk").empty());
	CHECK_EQ(s.world().area, std::string("kiln_lower"));
	CHECK(s.travelDestinations(TravelKind::DungeonExit).empty());
	CHECK(s.openMenu().empty());
	CHECK_EQ(s.travel(TravelKind::DungeonExit, "", "", "waymark_chalk").key, std::string("game.refuse.no_way_out"));
	CHECK(s.closeMenu().empty());
	test::placeParty(s, "tidewater", "start", Facing::East);
	s.world().visitedAreas.insert("saltgrass");
	CHECK(s.openMenu().empty());
	CHECK_EQ(s.travel(TravelKind::Town, "saltgrass", "", "homing_shell").key, std::string("game.refuse.no_travel_here"));
	const std::string area = "{\"id\": \"a\", \"kind\": \"town\", \"town_travel\": false, \"map\": [\"...\"], \"markers\": {\"m\": [0, 0]}}";
	const rules::Result<Area> parsed = parseArea("a.json", area);
	CHECK(parsed.ok() && !parsed.value->townTravel);
}

// A town's `return` lands outside it: listed by the town, it puts the party on the destination with its facing, and the
// arrival counts as coming from the town.
TEST(aReturnToATownCanLandOutsideIt) {
	GameData d = test::data();
	DungeonExitTarget way;
	way.area = "reed_path";
	way.at = {2, 4};
	way.facing = Facing::West;
	d.areas.at("tidewater").returnTo = way;
	d.areas.at("reed_path").arriveNotices = {{{"tidewater"}, false, 0}, {{}, true, 0}};
	Session s(d, SessionOptions());
	CHECK(s.newGame().empty());
	test::confirmLines(s);
	test::placeParty(s, "saltgrass", "south_gate", Facing::North);
	const std::vector<TravelDestination> towns = s.travelDestinations(TravelKind::Town);
	const auto tidewater = std::find_if(towns.begin(), towns.end(), [](const TravelDestination& t) { return t.id == "tidewater"; });
	CHECK(tidewater != towns.end() && tidewater->area == "reed_path" && tidewater->cell == (Cell{2, 4}) && tidewater->region == "coast");
	s.world().items["homing_shell"] = 1;
	CHECK(s.openMenu().empty());
	CHECK(s.travel(TravelKind::Town, "tidewater", "", "homing_shell").empty());
	CHECK(s.world().area == "reed_path" && s.world().position == (Cell{2, 4}) && s.world().facing == Facing::West);
	CHECK(!s.arrivalAnnounced());
	CHECK(s.world().trail.empty());
	CHECK(s.devWarp("saltgrass", "south_gate").empty());
	CHECK(s.devWarp("reed_path", "west_gate").empty());
	CHECK(s.arrivalAnnounced());
}

// A script's `warp ... quiet` announces nothing where the area would; a plain warp still does.
TEST(aQuietWarpAnnouncesNothing) {
	GameData d = test::withScript("events/bell_cove.ev",
		"event cove_quiet_warp unskippable\n"
		"\twarp reed_path west_gate quiet\n"
		"\tsay guide \"Quiet.\"\n"
		"\twarp saltgrass south_gate\n"
		"\twarp reed_path west_gate\n"
		"\tsay guide \"Named.\"\n"
		"end\n");
	Session s(d, SessionOptions());
	CHECK(s.newGame().empty());
	test::confirmLines(s);
	test::placeParty(s, "saltgrass", "south_gate", Facing::North);
	s.drainOutput();
	CHECK(s.devRunEvent("cove_quiet_warp").empty());
	CHECK(s.world().area == "reed_path" && s.linePending());
	CHECK(!s.arrivalAnnounced());
	CHECK(!test::outputHas(s.drainOutput(), "game.arrive"));
	s.confirmLine();
	CHECK(s.world().area == "reed_path" && s.linePending());
	CHECK(s.arrivalAnnounced());
	s.confirmLine();
}

// A town's `return` and `arrival_followers`, a port's and a script warp's `followers` place the followers on landing;
// each left out is game.json's followers_arrive_other.
TEST(returnsPortsArrivalsAndWarpsPlaceTheirOwnFollowers) {
	GameData d = test::withScript("events/bell_cove.ev", "event cove_bell unskippable\n\twarp tidewater start followers down\nend\n");
	d.areas.at("tidewater").arrivalFollowers = FollowersArrive::Up;
	DungeonExitTarget way;
	way.area = "reed_path";
	way.at = {2, 4};
	way.facing = Facing::West;
	way.followers = FollowersArrive::Behind;
	d.areas.at("saltgrass").returnTo = way;
	d.areas.at("lantern_barge").arrivalFollowers = FollowersArrive::Right;
	for (Port& p : d.areas.at("cinder_quay").ports) {
		p.followers = FollowersArrive::Up;
	}
	Session s(d, SessionOptions());
	CHECK(s.newGame().empty());
	test::confirmLines(s);
	const auto first = [&] { return s.world().trail.empty() ? Cell{-1, -1} : s.world().trail.front(); };
	test::placeParty(s, "reed_path", "east_gate", Facing::East);
	s.world().visitedAreas = {"tidewater", "saltgrass"};
	s.world().items["homing_shell"] = 2;
	CHECK(s.openMenu().empty());
	CHECK(s.travel(TravelKind::Town, "saltgrass", "", "homing_shell").empty());
	CHECK(s.world().area == "reed_path" && s.world().position == (Cell{2, 4}) && first() == (Cell{3, 4}));
	CHECK(s.openMenu().empty());
	CHECK(s.travel(TravelKind::Town, "tidewater", "", "homing_shell").empty());
	CHECK(s.world().area == "tidewater" && s.world().position == (Cell{3, 4}) && first() == (Cell{3, 3}));
	s.world().flags["travel.isles_open"] = true;
	s.world().flags["travel.dock_open"] = true;
	test::placeParty(s, "saltgrass", "pier_front", Facing::North);
	CHECK(s.interact().empty());
	CHECK(s.travel(TravelKind::Port, "quay_pier").empty());
	CHECK(s.world().area == "cinder_quay" && s.world().position == (Cell{6, 5}) && first() == (Cell{6, 4}));
	test::placeParty(s, "cinder_quay", "dock_front", Facing::South);
	CHECK(s.interact().empty());
	CHECK(s.world().area == "lantern_barge" && s.world().position == (Cell{1, 2}) && first() == (Cell{2, 2}));
	test::placeParty(s, "bell_cove", "bell_front", Facing::East);
	CHECK(s.interact().empty());
	test::confirmLines(s);
	CHECK(s.world().area == "tidewater" && s.world().position == (Cell{3, 4}) && first() == (Cell{3, 5}));
	CHECK(s.devWarp("tidewater", "start").empty());
	CHECK(s.world().trail.empty());
}

// Followers have their cells from the frame the party lands, also while an event runs and before any step: a travel
// landing through a town's `return`, then a load hook's warps (with `followers up`, with no `followers` word, and with a
// direction whose cell is a wall), each line read while the followers stand where the warp put them.
TEST(followersHaveCellsFromTheLandingThroughAScenesWarps) {
	GameData d = test::withScript("events/bell_cove.ev",
		"event cove_land unskippable\n"
		"\tset cove.quiet_seen\n"
		"\twarp reed_path lookout_west followers up\n"
		"\tsay guide \"Up.\"\n"
		"\twarp reed_path peddler_front\n"
		"\tsay guide \"Stacked.\"\n"
		"\twarp reed_path lookout_front followers left\n"
		"\tsay guide \"Wall.\"\n"
		"end\n");
	d.config.followersOnExits = true;
	DungeonExitTarget way;
	way.area = "reed_path";
	way.at = {2, 4};
	way.facing = Facing::West;
	d.areas.at("saltgrass").returnTo = way;
	Hook land;
	land.id = "land";
	land.trigger = HookTrigger::Load;
	land.event = "cove_land";
	land.blockFlag = "cove.quiet_seen";
	d.areas.at("reed_path").hooks.push_back(land);
	Session s(d, SessionOptions());
	CHECK(s.newGame().empty());
	test::confirmLines(s);
	test::placeParty(s, "tidewater", "inn_front", Facing::East);
	s.world().lineup = {"fighter", "mystic"};
	s.world().roster.push_back(rules::makePartyMember(d.db, *d.db.character("mystic"), 3));
	s.world().visitedAreas.insert("saltgrass");
	s.world().items["homing_shell"] = 1;
	const auto follower = [&] {
		const std::vector<FollowerView> f = s.followers();
		return f.size() == 1 && f[0].id == "mystic" ? f[0].cell : Cell{-1, -1};
	};
	CHECK(s.openMenu().empty());
	CHECK(s.travel(TravelKind::Town, "saltgrass", "", "homing_shell").empty());
	CHECK(s.mode() == Mode::Event && s.linePending());
	CHECK(s.world().position == (Cell{3, 5}) && follower() == (Cell{3, 4}));
	s.confirmLine();
	CHECK(s.mode() == Mode::Event && s.linePending());
	CHECK(s.world().position == (Cell{10, 6}) && follower() == (Cell{10, 6}));
	s.confirmLine();
	CHECK(s.mode() == Mode::Event && s.linePending());
	CHECK(s.world().position == (Cell{1, 2}) && follower() == (Cell{1, 2}));
	s.confirmLine();
	CHECK(s.mode() == Mode::Field && follower() == (Cell{1, 2}));
}
