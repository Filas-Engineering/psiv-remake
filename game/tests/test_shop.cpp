#include "test.h"

#include "game/runner.h"
#include "rules/progression.h"

#include <sstream>

using namespace game;

namespace {

void openStall(Session& s) {
	test::placeParty(s, "tidewater", "stall_front", Facing::North);
	CHECK(s.interact().empty());
	CHECK(s.mode() == Mode::Shop);
	CHECK(s.shop() != nullptr);
}

}

TEST(shopBuysWithinMoneyAndCarryLimits) {
	Session s(test::data(), SessionOptions());
	openStall(s);
	s.world().money = 50;
	s.world().items["tonic"] = 1;
	CHECK(s.buy("tonic", 3).empty());
	CHECK_EQ(s.world().money, 26);
	CHECK_EQ(s.world().items["tonic"], 4);
	CHECK(!s.buy("second_wind", 1).empty());
	CHECK_EQ(s.world().money, 26);
	CHECK(!s.buy("wake_chime", 1).empty());
	CHECK(!s.buy("tonic", 0).empty());
	s.world().money = 10000;
	CHECK(!s.buy("tonic", 96).empty());
	CHECK(s.buy("tonic", 95).empty());
	CHECK_EQ(s.world().items["tonic"], 99);
	CHECK(s.buy("grip_bands", 1).empty());
	CHECK_EQ(s.world().equipmentBag["grip_bands"], 1);
	CHECK(s.closeMenu().empty());
	CHECK(s.mode() == Mode::Field);
}

TEST(shopSellsAtItsPercentAndNeverWornEquipment) {
	Session s(test::data(), SessionOptions());
	openStall(s);
	s.world().money = 0;
	s.world().items["second_wind"] = 2;
	CHECK(s.sell("second_wind", 2).empty());
	CHECK_EQ(s.world().money, 30);
	CHECK(!s.world().items.count("second_wind"));
	CHECK(!s.sell("second_wind", 1).empty());
	CHECK(!s.sell("rivet_plate", 1).empty());
	CHECK(!s.sell("copper_blade", 1).empty());
	CHECK_EQ(s.world().member("fighter")->equipment.at(rules::EquipSlot::Weapon), std::string("copper_blade"));
}

TEST(restCostsMoneyRefillsTheRosterAndAutosaves) {
	Session s(test::data(), SessionOptions());
	test::placeParty(s, "tidewater", "inn_front", Facing::West);
	rules::PartyMember& fighter = *s.world().member("fighter");
	fighter.hp = 3;
	fighter.tp = 0;
	s.world().money = 5;
	CHECK(s.interact().empty());
	CHECK(s.inn() != nullptr);
	CHECK(!s.rest().empty());
	CHECK_EQ(fighter.hp, 3);
	s.world().money = 25;
	const int before = s.autosaveCount();
	CHECK(s.rest().empty());
	CHECK_EQ(s.world().money, 15);
	const rules::Stats stats = rules::memberStats(test::data().db, fighter);
	CHECK_EQ(fighter.hp, stats.maxHp);
	CHECK_EQ(fighter.tp, stats.maxTp);
	CHECK(s.mode() == Mode::Field);
	CHECK_EQ(s.autosaveCount(), before + 1);
}

TEST(chestsOpenOnceAndRemember) {
	Session s(test::data(), SessionOptions());
	test::placeParty(s, "bell_cove", "box_front", Facing::South);
	const int tonics = s.world().items["tonic"];
	CHECK(s.interact().empty());
	CHECK_EQ(s.world().items["tonic"], tonics + 1);
	CHECK_EQ(s.world().equipmentBag["rivet_plate"], 1);
	CHECK(s.world().flag("chest.cove_box"));
	CHECK(s.interact().empty());
	CHECK_EQ(s.world().items["tonic"], tonics + 1);
	CHECK(test::outputHas(s.drainOutput(), "empty"));
}

TEST(fieldItemsUseCoreFormulasAndAreKeptWhenUseless) {
	Session s(test::data(), SessionOptions());
	s.newGame();
	test::confirmLines(s);
	s.world().items = {{"tonic", 2}, {"second_wind", 1}, {"spark_flask", 1}};
	CHECK(s.openMenu().empty());
	rules::PartyMember& fighter = *s.world().member("fighter");
	CHECK(!s.useItem("tonic", "fighter").empty());
	CHECK_EQ(s.world().items["tonic"], 2);
	fighter.hp = 10;
	CHECK(s.useItem("tonic", "fighter").empty());
	CHECK_EQ(fighter.hp, 40);
	CHECK_EQ(s.world().items["tonic"], 1);
	CHECK(!s.useItem("second_wind", "fighter").empty());
	fighter.hp = 0;
	CHECK(!s.useItem("tonic", "fighter").empty());
	CHECK(s.useItem("second_wind", "fighter").empty());
	CHECK_EQ(fighter.hp, rules::memberStats(test::data().db, fighter).maxHp * 30 / 100);
	CHECK(!s.useItem("spark_flask", "fighter").empty());
	CHECK(!s.useItem("tonic", "mystic").empty());
}

TEST(equipmentSwapsThroughTheBag) {
	Session s(test::data(), SessionOptions());
	s.newGame();
	test::confirmLines(s);
	s.world().equipmentBag["rivet_plate"] = 1;
	s.world().equipmentBag["ember_rod"] = 1;
	CHECK(s.openMenu().empty());
	CHECK(!s.equip("fighter", "ember_rod").empty());
	CHECK(s.equip("fighter", "rivet_plate").empty());
	CHECK_EQ(s.world().member("fighter")->equipment.at(rules::EquipSlot::Body), std::string("rivet_plate"));
	CHECK(!s.world().equipmentBag.count("rivet_plate"));
	CHECK_EQ(s.world().equipmentBag["padded_coat"], 1);
	CHECK(s.unequip("fighter", rules::EquipSlot::Body).empty());
	CHECK_EQ(s.world().equipmentBag["rivet_plate"], 1);
}

TEST(levelUpsReportLearnedAbilities) {
	Session s(test::data(), SessionOptions());
	test::placeParty(s, "reed_path", "west_gate", Facing::East);
	s.world().roster.push_back(rules::makePartyMember(test::data().db, *test::data().db.character("medic"), 3));
	s.world().lineup.push_back("medic");
	rules::PartyMember& medic = s.world().roster.back();
	medic.experience = 144;
	s.world().roster[0] = rules::makePartyMember(test::data().db, *test::data().db.character("fighter"), 20);
	VisibleEnemy e;
	e.id = 7;
	e.zone = "west_reeds";
	e.encounter = "training";
	e.spawn = e.position = {2, 4};
	s.world().enemies.push_back(e);
	s.walk(Facing::East);
	CHECK(s.mode() == Mode::Battle);
	test::fightToTheEnd(s);
	CHECK(s.mode() == Mode::Field);
	CHECK_EQ(s.world().member("medic")->level, 4);
	const std::vector<Output> output = s.drainOutput();
	CHECK(test::outputHas(output, "Test Medic reached level 4."));
	CHECK(test::outputHas(output, "Test Medic learned Renew."));
	// The level-up's steps: one level, its stat gains from the level stats, the ability learned at it.
	const EndedBattle* ended = s.endedBattle();
	const rules::CharacterDef& def = *test::data().db.character("medic");
	CHECK(ended != nullptr);
	for (const LevelUpView& up : ended ? ended->levelUps : std::vector<LevelUpView>{}) {
		if (up.member != "medic") {
			continue;
		}
		CHECK_EQ(up.steps.size(), std::size_t(1));
		CHECK_EQ(up.steps[0].level, 4);
		CHECK_EQ(up.steps[0].gained.maxHp, rules::statsAtLevel(def, 4).maxHp - rules::statsAtLevel(def, 3).maxHp);
		CHECK_EQ(up.steps[0].gained.agility, rules::statsAtLevel(def, 4).agility - rules::statsAtLevel(def, 3).agility);
		CHECK(up.steps[0].learned == up.learned);
	}
	CHECK(s.world().enemies.empty());
	CHECK_EQ(s.world().graceMs, test::data().config.graceMs);
}

// game.json bag_slots (R174): shops refuse what the bag cannot hold, whole purchases only; a chest that does not fit stays
// shut and opens later; under bag_stacking single every item is a slot; equipment takes none.
TEST(theBagHasSlotsWhenTheDataGivesThem) {
	GameData data = test::data();
	data.config.bagSlots = 2;
	Session s(data, SessionOptions());
	openStall(s);
	s.world().money = 10000;
	s.world().items = {{"tonic", 1}};
	CHECK_EQ(s.bagSlotsUsed(), 1);
	CHECK(s.buy("clear_gel", 1).empty());
	CHECK_EQ(s.bagRoom("spark_flask"), 0);
	CHECK_EQ(s.buy("spark_flask", 1).key, std::string("game.refuse.bag_full"));
	CHECK(s.buy("tonic", 5).empty());
	CHECK(s.buy("grip_bands", 1).empty());
	CHECK(s.closeMenu().empty());
	test::placeParty(s, "tidewater", "crate_front", Facing::South);
	s.world().items = {{"clear_gel", 1}, {"spark_flask", 1}};
	CHECK(s.interact().empty());
	CHECK(test::outputHas(s.drainOutput(), "the chest stays shut"));
	CHECK(!s.world().flag("chest.tidewater_crate"));
	s.world().items.erase("spark_flask");
	CHECK(s.interact().empty());
	CHECK(s.world().flag("chest.tidewater_crate") && s.world().items.at("tonic") == 2);

	data.config.bagSingle = true;
	Session single(data, SessionOptions());
	openStall(single);
	single.world().money = 10000;
	single.world().items = {{"tonic", 1}};
	CHECK_EQ(single.bagRoom("tonic"), 1);
	CHECK_EQ(single.buy("tonic", 2).key, std::string("game.refuse.bag_full"));
	CHECK(single.buy("tonic", 1).empty());
	CHECK_EQ(single.bagSlotsUsed(), 2);
}

// game.json bag_full_choice: a chest of one thing the full bag has no room for waits as a find: leaving it keeps the chest
// shut, a key item cannot be swapped out, a swap takes it in a slot's place, a use spends it on a member; either sets the
// chest's flag.
TEST(aFullBagCanSwapUseOrLeaveAFind) {
	GameData data = test::data();
	data.config.bagSlots = 2;
	data.config.bagFullChoice = true;
	data.areas.at("tidewater").chests.at(0).items = {{"tonic", 1}};
	data.db.items.at("spark_flask").discardable = false;
	Session s(data, SessionOptions());
	test::placeParty(s, "tidewater", "crate_front", Facing::South);
	s.world().items = {{"clear_gel", 1}, {"spark_flask", 1}};
	CHECK(!s.pendingFind());
	CHECK_EQ(s.leaveFind().key, std::string("game.refuse.no_find"));
	CHECK(s.interact().empty());
	CHECK(s.pendingFind() && s.pendingFind()->id == "tonic" && s.pendingFind()->chestFlag == "chest.tidewater_crate");
	CHECK(s.leaveFind().empty());
	CHECK(!s.pendingFind() && !s.world().flag("chest.tidewater_crate"));
	CHECK(s.interact().empty());
	CHECK_EQ(s.swapFind("spark_flask").key, std::string("game.refuse.not_discardable"));
	CHECK(s.swapFind("clear_gel").empty());
	CHECK(!s.pendingFind() && s.world().flag("chest.tidewater_crate"));
	CHECK(s.world().items == (std::map<std::string, int>{{"spark_flask", 1}, {"tonic", 1}}));

	Session use(data, SessionOptions());
	test::placeParty(use, "tidewater", "crate_front", Facing::South);
	use.world().items = {{"clear_gel", 1}, {"spark_flask", 1}};
	use.world().roster.front().hp = 1;
	CHECK(use.interact().empty());
	CHECK(use.useFind(use.world().lineup.front()).empty());
	CHECK(!use.pendingFind() && use.world().flag("chest.tidewater_crate"));
	CHECK(use.world().items == (std::map<std::string, int>{{"clear_gel", 1}, {"spark_flask", 1}}));
	CHECK(use.world().roster.front().hp > 1);
}

// bag_full_choice: a bag item used up while a find waits leaves the slot the find then takes.
TEST(aBagItemUsedForAFindMakesRoomForIt) {
	GameData data = test::data();
	data.config.bagSlots = 2;
	data.config.bagFullChoice = true;
	data.areas.at("tidewater").chests.at(0).items = {{"clear_gel", 1}};
	data.config.presentation.chestOpenedNotice = true;
	Session s(data, SessionOptions());
	test::placeParty(s, "tidewater", "crate_front", Facing::South);
	s.world().items = {{"tonic", 1}, {"spark_flask", 1}};
	s.world().roster.front().hp = 1;
	CHECK_EQ(s.useBagForFind("tonic", s.world().lineup.front()).key, std::string("game.refuse.no_find"));
	s.drainOutput();
	CHECK(s.interact().empty());
	std::vector<std::string> keys;
	for (const Output& o : s.drainOutput()) {
		if (o.kind == OutputKind::Notice) {
			keys.push_back(o.message.key);
		}
	}
	CHECK(keys == (std::vector<std::string>{"game.chest_opened", "game.bag_full"}));
	CHECK(s.useBagForFind("tonic", s.world().lineup.front()).empty());
	CHECK(!s.pendingFind() && s.world().flag("chest.tidewater_crate"));
	CHECK(s.world().items == (std::map<std::string, int>{{"clear_gel", 1}, {"spark_flask", 1}}));
	CHECK(s.world().roster.front().hp > 1);
}

// game.json bag_counts_equipment: unworn pieces take slots too; taking one off needs a free slot, and putting on one that
// sends two pieces back needs room for the second.
TEST(equipmentCanTakeBagSlots) {
	GameData data = test::data();
	data.config.bagSlots = 2;
	data.config.bagSingle = true;
	data.config.bagCountsEquipment = true;
	Session s(data, SessionOptions());
	openStall(s);
	s.world().money = 10000;
	s.world().items = {{"tonic", 1}};
	s.world().equipmentBag = {{"tin_cap", 1}};
	CHECK_EQ(s.bagSlotsUsed(), 2);
	CHECK_EQ(s.bagRoom("grip_bands"), 0);
	CHECK_EQ(s.buy("grip_bands", 1).key, std::string("game.refuse.bag_full"));
	CHECK(s.closeMenu().empty());
	test::placeParty(s, "tidewater", "start", Facing::East);
	CHECK(s.openMenu().empty());
	CHECK_EQ(s.unequip("fighter", rules::EquipSlot::Head).key, std::string("game.refuse.bag_full"));
	CHECK_EQ(s.world().member("fighter")->equipment.at(rules::EquipSlot::Head), std::string("tin_cap"));
	// A swap in one slot sends one piece back for the one put on.
	CHECK(s.equip("fighter", "tin_cap").empty());
	CHECK_EQ(s.bagSlotsUsed(), 2);
	// The cleaver sends the blade and the buckler back: one slot more than the bag has.
	s.world().items.clear();
	s.world().member("fighter")->equipment[rules::EquipSlot::LeftHand] = "driftwood_buckler";
	s.world().equipmentBag = {{"kelp_cleaver", 1}, {"tin_cap", 1}};
	CHECK_EQ(s.equip("fighter", "kelp_cleaver").key, std::string("game.refuse.bag_full"));
	s.world().equipmentBag.erase("tin_cap");
	CHECK(s.equip("fighter", "kelp_cleaver").empty());
	CHECK_EQ(s.bagSlotsUsed(), 2);

	data.config.bagCountsEquipment = false;
	Session off(data, SessionOptions());
	off.world().items = {{"tonic", 2}};
	off.world().equipmentBag = {{"tin_cap", 3}};
	CHECK_EQ(off.bagSlotsUsed(), 2);
	CHECK(off.bagRoom("grip_bands") > 0);
}

// game.json autosave false (R175): no autosave is written at any point, and the session says so.
TEST(autosavesCanBeTurnedOff) {
	GameData data = test::data();
	data.config.autosave = false;
	SessionOptions options;
	options.saveDirectory = test::freshDirectory("no_autosave");
	Session s(data, options);
	CHECK(!s.autosaveOn());
	CHECK(s.newGame().empty());
	test::confirmLines(s);
	CHECK(s.devWarp("reed_path", "west_gate").empty());
	for (const Output& o : s.drainOutput()) {
		CHECK(o.kind != OutputKind::Autosave);
	}
	CHECK_EQ(s.autosaveCount(), 0);
	data.config.autosave = true;
	data.config.autosaveSlots = 0;
	Session none(data, SessionOptions());
	CHECK(!none.autosaveOn());
}
