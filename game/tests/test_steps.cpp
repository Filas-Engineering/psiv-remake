#include "test.h"

#include "game/check.h"

#include <algorithm>
#include <cstdlib>

using namespace game;

namespace {

// The adventure with the Drowned Kiln's lower floor emptied for walking: its first row open from wall to wall, no hooks,
// zones or chests, and the step time given (with a fraction kept in microseconds).
GameData openKiln(double stepMs, bool exact) {
	GameData d = test::data();
	Area& kiln = d.areas.at("kiln_lower");
	kiln.hooks.clear();
	kiln.zones.clear();
	kiln.chests.clear();
	kiln.stepUs = static_cast<std::int64_t>(stepMs * 1000 + 0.5);
	kiln.stepMs = static_cast<int>(stepMs + 0.5);
	d.config.exactSteps = exact;
	return d;
}

Session& onKiln(Session& s, Cell cell, Facing facing) {
	s.newGame();
	test::confirmLines(s);
	CHECK(s.devWarpCell("kiln_lower", cell).empty());
	test::confirmLines(s);
	s.devEncounters(false);
	s.face(facing);
	return s;
}

const Chest& someChest() {
	for (const auto& [id, area] : test::data().areas) {
		if (!area.chests.empty()) {
			return area.chests.front();
		}
	}
	static Chest none;
	return none;
}

}

// R108: under step_timing exact a fractional step time is kept on average over any distance; ticks round each step up
// to whole ticks as before.
TEST(exactStepTimingKeepsFractionalStepTimes) {
	const int tick = test::data().config.tickMs;
	for (bool exact : {false, true}) {
		const GameData d = openKiln(133.5, exact);
		Session s(d, SessionOptions());
		onKiln(s, {1, 1}, Facing::East);
		const int ticks = 40;
		for (int i = 0; i < ticks; ++i) {
			s.update(tick, {true, Facing::East});
		}
		const int moved = s.world().position.x - 1;
		const int expected = exact ? ticks * tick * 1000 / 133500 : ticks / ((134 + tick - 1) / tick);
		CHECK_EQ(moved, expected);
		if (exact) {
			// The progress carries what is past the last step, in microseconds.
			CHECK_EQ(s.fieldMotion().stepProgressUs, static_cast<std::int64_t>(ticks) * tick * 1000 - expected * 133500LL);
			CHECK_EQ(s.fieldMotion().stepUs, 133500);
			CHECK_EQ(s.fieldMotion().stepMs, 134);
		}
	}
}

// R108: positions do not depend on how the host splits its frame time: one update of the whole time, and many small ones
// of uneven sizes, leave the leader on the same cell with the same carried progress.
TEST(exactStepTimingDoesNotDependOnUpdateSize) {
	const GameData d = openKiln(133.5, true);
	Session whole(d, SessionOptions());
	Session pieces(d, SessionOptions());
	onKiln(whole, {1, 1}, Facing::East);
	onKiln(pieces, {1, 1}, Facing::East);
	const int sizes[] = {7, 16, 1, 33, 50, 3, 120, 17, 9, 61};
	int total = 0;
	for (int round = 0; round < 6; ++round) {
		for (int ms : sizes) {
			pieces.update(ms, {true, Facing::East});
			total += ms;
		}
		whole.update(total, {true, Facing::East});
		total = 0;
		CHECK(whole.world().position == pieces.world().position);
		CHECK_EQ(whole.fieldMotion().stepProgressUs, pieces.fieldMotion().stepProgressUs);
	}
	CHECK(whole.world().position.x > 10);
}

// R108: a save under exact timing keeps the carried step progress and the part of a tick not yet played.
TEST(exactStepTimingSavesTheCarry) {
	const GameData d = openKiln(133.5, true);
	Session s(d, SessionOptions());
	onKiln(s, {1, 1}, Facing::East);
	s.update(1237, {true, Facing::East});
	const std::int64_t carried = s.fieldMotion().stepProgressUs;
	CHECK(carried > 0);
	std::string text;
	CHECK(s.saveText(text).empty());
	CHECK(text.find("step_carry") != std::string::npos);
	Session loaded(d, SessionOptions());
	CHECK(loaded.loadSaveText(text).empty());
	CHECK_EQ(loaded.fieldMotion().stepProgressUs, carried);
	s.update(500, {true, Facing::East});
	loaded.update(500, {true, Facing::East});
	CHECK(s.world().position == loaded.world().position);

	// Under ticks nothing new is written.
	const GameData ticks = openKiln(250, false);
	Session t(ticks, SessionOptions());
	onKiln(t, {1, 1}, Facing::East);
	t.update(1237, {true, Facing::East});
	CHECK(t.saveText(text).empty());
	CHECK(text.find("step_carry") == std::string::npos);
	CHECK(text.find("tick_carry") == std::string::npos);
}

// The second player's walker joins behind the leader on its first direction, then steps onto free floor at the walking
// pace; a wall and the leader's cell refuse it, and the leader cannot step onto it. Without a guest direction there is
// no guest.
TEST(aGuestWalkerStepsOntoFreeCellsOnly) {
	const GameData d = openKiln(250, false);
	const auto guest = [](Facing direction) {
		FieldInput input;
		input.guest = direction;
		return input;
	};
	Session s(d, SessionOptions());
	onKiln(s, {5, 1}, Facing::East);
	CHECK(!s.world().guest);
	s.update(d.config.tickMs, guest(Facing::North));
	CHECK(s.world().guest == (Cell{4, 1}) && s.world().guestFacing == Facing::North);
	s.update(500, guest(Facing::North));
	CHECK(s.world().guest == (Cell{4, 1}));
	s.update(500, guest(Facing::East));
	CHECK(s.world().guest == (Cell{4, 1}) && s.world().guestFacing == Facing::East);
	s.update(200, guest(Facing::West));
	CHECK(s.world().guest == (Cell{4, 1}));
	s.update(50, guest(Facing::West));
	CHECK(s.world().guest == (Cell{3, 1}) && s.world().position == (Cell{5, 1}));
	s.update(250, {true, Facing::West});
	CHECK(s.world().position == (Cell{4, 1}));
	CHECK(!s.canStep(Facing::West));
	CHECK_EQ(s.walk(Facing::West).key, std::string("game.refuse.blocked"));
	s.clearGuest();
	CHECK(!s.world().guest);
	CHECK(s.canStep(Facing::West));
	CHECK_EQ(s.interactAsGuest().key, std::string("game.refuse.nothing_there"));
	s.update(d.config.tickMs, guest(Facing::North));
	const Cell leader = s.world().position;
	CHECK(s.world().guest);
	CHECK_EQ(s.interactAsGuest().key, std::string("game.refuse.nothing_there"));
	CHECK(s.world().position == leader);

	Session alone(d, SessionOptions());
	onKiln(alone, {5, 1}, Facing::East);
	alone.update(250, {true, Facing::West});
	CHECK(alone.world().position == (Cell{4, 1}) && !alone.world().guest);
	std::string text;
	CHECK(alone.saveText(text).empty());
	CHECK(text.find("\nguest ") == std::string::npos);
}

// The guest walker is saved, stands on an exit without taking it, and comes along beside the leader through one.
TEST(aGuestWalkerIsSavedAndFollowsTheLeaderThroughAnExit) {
	const GameData d = openKiln(250, false);
	FieldInput north;
	north.guest = Facing::North;
	Session s(d, SessionOptions());
	onKiln(s, {36, 37}, Facing::West);
	s.update(d.config.tickMs, north);
	CHECK(s.world().guest == (Cell{37, 37}) && s.world().area == "kiln_lower");
	s.update(250, north);
	CHECK(s.world().guest == (Cell{37, 36}) && s.world().area == "kiln_lower");
	std::string text;
	CHECK(s.saveText(text).empty());
	CHECK(text.find("\nguest 37 36 north\n") != std::string::npos);

	Session loaded(d, SessionOptions());
	CHECK(loaded.loadSaveText(text).empty());
	CHECK(loaded.world().guest == (Cell{37, 36}) && loaded.world().guestFacing == Facing::North);
	CHECK(loaded.walk(Facing::East).empty());
	test::confirmLines(loaded);
	CHECK_EQ(loaded.world().area, std::string("kiln_upper"));
	const Cell leader = loaded.world().position;
	const Cell beside = loaded.world().guest.value_or(Cell{-1, -1});
	CHECK_EQ(std::abs(beside.x - leader.x) + std::abs(beside.y - leader.y), 1);
	CHECK(loaded.saveText(text).empty());
	CHECK(text.find("\nguest " + std::to_string(beside.x) + " " + std::to_string(beside.y) + " ") != std::string::npos);
}

// R107: arrive_notice walked announces an area only when the party walks in through an exit; never announces none; an
// area's own arrive_notice false silences it under always.
TEST(arriveNoticeFollowsHowThePartyArrives) {
	GameData walked = test::data();
	walked.config.arriveNotice = ArriveNotice::Walked;
	Session s(walked, SessionOptions());
	s.newGame();
	CHECK(!test::outputHas(s.drainOutput(), "game.arrive"));
	CHECK(!s.arrivalAnnounced());
	test::confirmLines(s);
	CHECK(s.devWarp("reed_path", "west_gate").empty());
	CHECK(!test::outputHas(s.drainOutput(), "game.arrive"));
	CHECK(!s.arrivalAnnounced());
	// Walk back west through the reed path's exit to Tidewater Landing.
	const Area& path = *s.area();
	const Exit& exit = *std::find_if(path.exits.begin(), path.exits.end(), [](const Exit& e) { return e.toArea == "tidewater"; });
	CHECK(s.devWarpCell("reed_path", {exit.at.x + 1, exit.at.y}).empty());
	s.drainOutput();
	s.devEncounters(false);
	s.update(path.stepMs + walked.config.tickMs, {true, Facing::West});
	s.update(walked.config.tickMs);
	CHECK_EQ(s.world().area, std::string("tidewater"));
	CHECK(s.arrivalAnnounced());

	GameData never = test::data();
	never.config.arriveNotice = ArriveNotice::Never;
	Session n(never, SessionOptions());
	n.newGame();
	CHECK(!test::outputHas(n.drainOutput(), "game.arrive"));

	GameData quiet = test::data();
	quiet.areas.at("tidewater").arriveNotice = false;
	Session q(quiet, SessionOptions());
	q.newGame();
	CHECK(!test::outputHas(q.drainOutput(), "game.arrive"));
	CHECK(!q.arrivalAnnounced());
	test::confirmLines(q);
	CHECK(q.devWarp("reed_path", "west_gate").empty());
	CHECK(q.arrivalAnnounced());
}

// game.json arrive_hold_ms: after an announced arrival the leader stands and the area's load hook waits that long of
// field time; an entry that announces nothing holds nothing, and the default holds nothing either.
TEST(anAnnouncedArrivalHoldsTheFieldAndItsLoadHooks) {
	for (auto [hold, announce] : {std::pair{0, true}, std::pair{500, true}, std::pair{500, false}}) {
		GameData d = test::withScript("events/bell_cove.ev",
			"event path_land unskippable\n"
			"\tsay guide \"Here.\"\n"
			"end\n");
		d.config.arriveHoldMs = hold;
		d.areas.at("reed_path").arriveNotice = announce;
		Hook land;
		land.id = "land";
		land.trigger = HookTrigger::Load;
		land.event = "path_land";
		d.areas.at("reed_path").hooks.push_back(land);
		Session s(d, SessionOptions());
		CHECK(s.newGame().empty());
		test::confirmLines(s);
		s.devEncounters(false);
		test::placeParty(s, "tidewater", "start", Facing::East);
		const Area& town = *s.area();
		const Exit& exit = *std::find_if(town.exits.begin(), town.exits.end(), [](const Exit& e) { return e.toArea == "reed_path"; });
		const Facing way = exit.at.x == 0 ? Facing::West : Facing::East;
		CHECK(s.devWarpCell("tidewater", {exit.at.x + (way == Facing::West ? 1 : -1), exit.at.y}).empty());
		test::confirmLines(s);
		// The warp into the town announces it too: its own hold runs out first, then the town's own load hooks run.
		s.update(hold + d.config.tickMs);
		test::confirmLines(s);
		s.update(town.stepMs, {true, way});
		CHECK_EQ(s.world().area, std::string("reed_path"));
		const bool held = hold > 0 && announce;
		CHECK_EQ(s.mode() == Mode::Field, held);
		if (held) {
			const Cell landed = s.world().position;
			CHECK(!s.canStep(Facing::East));
			int ms = 0;
			while (s.mode() == Mode::Field && ms < 2 * hold) {
				CHECK(s.world().position == landed);
				s.update(d.config.tickMs, {true, Facing::East});
				ms += d.config.tickMs;
			}
			CHECK(s.mode() == Mode::Event);
			CHECK(s.world().position == landed);
			CHECK(ms > hold - 3 * d.config.tickMs && ms <= hold);
		}
	}
}

// game.json arrive_hold_skip_ms: an interact once that much of an announced arrival's hold has run ends the hold and the
// area's load hook starts; one before it, or any without the option, leaves the hold to run out.
TEST(anInteractEndsAnArrivalHoldOnceItsSkipTimeHasRun) {
	for (int skip : {0, 200}) {
		GameData d = test::withScript("events/bell_cove.ev",
			"event path_land unskippable\n"
			"\tsay guide \"Here.\"\n"
			"end\n");
		d.config.arriveHoldMs = 600;
		d.config.arriveHoldSkipMs = skip;
		Hook land;
		land.id = "land";
		land.trigger = HookTrigger::Load;
		land.event = "path_land";
		d.areas.at("reed_path").hooks.push_back(land);
		Session s(d, SessionOptions());
		CHECK(s.newGame().empty());
		test::confirmLines(s);
		s.devEncounters(false);
		test::placeParty(s, "tidewater", "start", Facing::East);
		const Area& town = *s.area();
		const Exit& exit = *std::find_if(town.exits.begin(), town.exits.end(), [](const Exit& e) { return e.toArea == "reed_path"; });
		const Facing way = exit.at.x == 0 ? Facing::West : Facing::East;
		CHECK(s.devWarpCell("tidewater", {exit.at.x + (way == Facing::West ? 1 : -1), exit.at.y}).empty());
		test::confirmLines(s);
		s.update(d.config.arriveHoldMs + d.config.tickMs);
		test::confirmLines(s);
		s.update(town.stepMs, {true, way});
		CHECK_EQ(s.world().area, std::string("reed_path"));
		CHECK(s.mode() == Mode::Field);
		CHECK(!s.canStep(Facing::East));
		// too soon: the hold goes on
		s.interact();
		CHECK(s.mode() == Mode::Field);
		int ms = 0;
		while (ms < 300) {
			s.update(d.config.tickMs);
			ms += d.config.tickMs;
		}
		CHECK(s.mode() == Mode::Field);
		s.interact();
		CHECK_EQ(s.mode() == Mode::Event, skip > 0);
	}
}

// game.json wait_carry: a script's run of waits takes their total time (63 updates of 16 ms for 0.45 + 0.25 + 0.3 s)
// instead of each running to the end of the update it ends in (29 + 16 + 19).
TEST(waitCarryMakesARunOfScriptWaitsTakeTheirTotalTime) {
	for (bool carry : {false, true}) {
		GameData d = test::withScript("events/bell_cove.ev",
			"event pause_run unskippable\n"
			"\twait 0.45\n"
			"\twait 0.25\n"
			"\twait 0.3\n"
			"end\n");
		d.config.waitCarry = carry;
		Session s(d, SessionOptions());
		CHECK(s.newGame().empty());
		test::confirmLines(s);
		CHECK(s.devRunEvent("pause_run").empty());
		int updates = 0;
		while (s.mode() == Mode::Event && updates < 200) {
			s.update(16);
			++updates;
		}
		CHECK_EQ(updates, carry ? 63 : 64);
	}
}

// R109: a marked counter (a '=' cell, or one the area's `counters` lists) passes interaction to what stands behind it,
// used as if faced, and the target query reports it; a keeper standing behind one opens its shop.
TEST(markedCountersPassInteractionAcross) {
	GameData d = openKiln(250, false);
	Area& kiln = d.areas.at("kiln_lower");
	kiln.rows[2][5] = '=';
	kiln.counters.insert({5, 2});
	Chest chest = someChest();
	chest.at = {5, 3};
	kiln.chests.push_back(chest);
	// A listed counter on a water cell.
	kiln.counters.insert({3, 2});
	Chest second = chest;
	second.id = chest.id + "_second";
	second.flag = chest.flag + "_second";
	second.at = {3, 3};
	kiln.chests.push_back(second);
	Session s(d, SessionOptions());
	onKiln(s, {5, 1}, Facing::South);
	std::optional<InteractTarget> t = s.interactTarget();
	CHECK(t.has_value());
	CHECK(t && t->kind == InteractKind::Chest && t->across && (t->cell == Cell{5, 3}));
	CHECK(s.interactAt({5, 3}).has_value());
	CHECK(s.interact().empty());
	test::confirmLines(s);
	CHECK(s.world().flag(chest.flag));
	CHECK(s.devWarpCell("kiln_lower", {3, 1}).empty());
	test::confirmLines(s);
	s.face(Facing::South);
	t = s.interactTarget();
	CHECK(t && t->kind == InteractKind::Chest && t->id == second.id && t->across);

	// The yard's trader stands behind a counter in front of its stall, which is elsewhere.
	GameData yard = test::backgroundData();
	Area& w = yard.areas.at("wren_yard");
	w.shops[0].at = Cell{12, 0};
	w.rows[2][9] = '=';
	w.counters.insert({9, 2});
	Session y(yard, SessionOptions());
	y.newGame();
	test::confirmLines(y);
	CHECK(y.devWarpCell("wren_yard", {9, 3}).empty());
	test::confirmLines(y);
	y.face(Facing::North);
	t = y.interactTarget();
	CHECK(t && t->kind == InteractKind::Shop && t->keeper == "yard_trader" && t->across);
	CHECK(y.interact().empty());
	CHECK(y.mode() == Mode::Shop);
}

// R109: the data check counts a point behind a marked counter as reached from the floor two cells away.
TEST(dataCheckReachesAcrossMarkedCounters) {
	GameData d = openKiln(250, false);
	Area& kiln = d.areas.at("kiln_lower");
	Chest chest = someChest();
	chest.at = {20, 3};
	kiln.rows[3][19] = '#';
	kiln.rows[3][21] = '#';
	kiln.rows[4][20] = '#';
	kiln.rows[2][20] = '#';
	kiln.chests.push_back(chest);
	const auto unreached = [&](const GameData& data) {
		for (const rules::Problem& p : crossCheck(data, true)) {
			if (p.message.key == "check.object_not_reached" && !p.message.params.empty() && p.message.params[0].find(chest.id) != std::string::npos) {
				return true;
			}
		}
		return false;
	};
	CHECK(unreached(d));
	kiln.rows[2][20] = '=';
	kiln.counters.insert({20, 2});
	CHECK(!unreached(d));
}
