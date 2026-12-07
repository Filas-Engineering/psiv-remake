// What the remake's rules core computes from the converted data, one query per input line, one JSON line out.
//
//   clang++ -std=c++17 -O1 -Icore/include tools/import/verify/remake_probe.cpp core/build/librules.a -o OUT
//   OUT DATA_DIR < queries
//
// Queries:
//   member CHAR LEVEL RIGHT LEFT HEAD BODY   memberCombatant for the character at the level wearing those pieces
//                                            (equipment ids, - for an empty place)
//   enemy ID                                 the enemy's stats, affinities, attack element and basic attack
//   vehicle ID                               the vehicle's stats, affinities, basic attack and skills
//   damage ATTACK DEFENSE BONUS AFFINITY SPREAD   with the rules' wraparound and floor at affinity 0
//   heal POWER MENTAL SPREAD
//   rules                                    the battle rules the data set
#include "rules/battle.h"
#include "rules/database.h"
#include "rules/formulas.h"
#include "rules/loader.h"
#include "rules/names.h"
#include "rules/vehicle.h"

#include <iostream>
#include <sstream>
#include <string>

using namespace rules;

namespace {

void statsJson(std::ostream& out, const Stats& s) {
	out << "\"hp\":" << s.maxHp << ",\"tp\":" << s.maxTp << ",\"strength\":" << s.strength << ",\"mental\":" << s.mental
		<< ",\"agility\":" << s.agility << ",\"dexterity\":" << s.dexterity << ",\"defense\":" << s.defense
		<< ",\"magic_defense\":" << s.magicDefense << ",\"critical\":" << s.critical << ",\"evasion\":" << s.evasion;
}

void affinitiesJson(std::ostream& out, const Database& db, const Affinities& affinities, int neutral) {
	out << "\"affinities\":{";
	bool first = true;
	for (const std::string& id : db.elementIds()) {
		Element e{id};
		auto it = affinities.find(e);
		out << (first ? "" : ",") << "\"" << id << "\":" << (it == affinities.end() ? neutral : it->second);
		first = false;
	}
	out << "}";
}

}

int main(int argc, char** argv) {
	if (argc < 2) {
		std::cerr << "usage: remake_probe DATA_DIR < queries\n";
		return 2;
	}
	Result<Database> loaded = loadDatabaseFromDirectory(argv[1]);
	if (!loaded.ok()) {
		std::cerr << loaded.error << "\n";
		return 1;
	}
	const Database& db = *loaded.value;
	const BattleRules& rules = db.battleRules;
	std::string line;
	while (std::getline(std::cin, line)) {
		std::istringstream in(line);
		std::string cmd;
		in >> cmd;
		std::ostringstream out;
		if (cmd == "member") {
			std::string id, right, left, head, body;
			int level = 1;
			in >> id >> level >> right >> left >> head >> body;
			auto it = db.characters.find(id);
			if (it == db.characters.end()) {
				std::cout << "{\"error\":\"no character " << id << "\"}" << std::endl;
				continue;
			}
			PartyMember m;
			m.characterId = id;
			m.level = level;
			const std::pair<EquipSlot, std::string> worn[] = {{EquipSlot::Weapon, right}, {EquipSlot::LeftHand, left},
				{EquipSlot::Head, head}, {EquipSlot::Body, body}};
			std::string missing;
			for (const auto& [slot, piece] : worn) {
				if (piece == "-") {
					continue;
				}
				if (!db.equipment.count(piece)) {
					missing += piece + " ";
					continue;
				}
				m.equipment[slot] = piece;
			}
			Combatant c = memberCombatant(db, m);
			out << "{";
			statsJson(out, c.stats);
			// Core's attack stat: strength plus every worn piece's attack bonus.
			out << ",\"attack\":" << c.stats.strength + c.attackBonus;
			out << ",\"basic_attack\":\"" << c.basicAttack << "\",\"attack_element\":\"" << toString(c.attackElement)
				<< "\",\"missing\":\"" << missing << "\",";
			affinitiesJson(out, db, c.affinities, c.neutralAffinity);
			out << ",\"abilities\":[";
			for (size_t i = 0; i < c.abilities.size(); ++i) {
				out << (i ? "," : "") << "\"" << c.abilities[i] << "\"";
			}
			out << "]}";
		} else if (cmd == "enemy") {
			std::string id;
			in >> id;
			auto it = db.enemies.find(id);
			if (it == db.enemies.end()) {
				std::cout << "{\"error\":\"no enemy " << id << "\"}" << std::endl;
				continue;
			}
			const EnemyDef& e = it->second;
			out << "{";
			statsJson(out, e.stats);
			// Core's attack stat: the record's attack word, else strength.
			out << ",\"attack\":" << (e.stats.attack >= 0 ? e.stats.attack : e.stats.strength);
			out << ",\"basic_attack\":\"" << e.basicAttack << "\",\"attack_element\":\"" << toString(e.attackElement)
				<< "\",\"experience\":" << e.experience << ",\"currency\":" << e.currency << ",";
			affinitiesJson(out, db, e.affinities, rules.affinityDivisor);
			out << "}";
		} else if (cmd == "vehicle") {
			std::string id;
			in >> id;
			const VehicleDef* v = db.vehicle(id);
			if (!v) {
				std::cout << "{\"error\":\"no vehicle " << id << "\"}" << std::endl;
				continue;
			}
			out << "{";
			statsJson(out, v->stats);
			out << ",\"attack\":" << (v->stats.attack >= 0 ? v->stats.attack : v->stats.strength);
			out << ",\"basic_attack\":\"" << v->basicAttack << "\",";
			affinitiesJson(out, db, v->affinities, rules.affinityDivisor);
			out << ",\"abilities\":[";
			for (size_t i = 0; i < v->abilities.size(); ++i) {
				out << (i ? "," : "") << "\"" << v->abilities[i] << "\"";
			}
			out << "]}";
		} else if (cmd == "damage") {
			int a = 0, d = 0, b = 0, aff = 0, s = 0;
			in >> a >> d >> b >> aff >> s;
			out << "{\"damage\":" << formulas::damage(a, d, b, aff, s, rules.affinityDivisor, rules.damageWraparound, rules.immuneMinDamage) << "}";
		} else if (cmd == "heal") {
			int p = 0, m = 0, s = 0;
			in >> p >> m >> s;
			out << "{\"heal\":" << formulas::healAmount(p, m, s) << "}";
		} else if (cmd == "rules") {
			out << "{\"affinity_divisor\":" << rules.affinityDivisor << ",\"neutral\":" << rules.elementlessHitAffinity()
				<< ",\"defended\":" << rules.defendedAffinity() << ",\"magic_defense\":" << (rules.magicDefense ? "true" : "false")
				<< ",\"surprise_rounds\":" << rules.surpriseRounds << ",\"defend_from_turn\":" << (rules.defendFromTurn ? "true" : "false")
				<< ",\"immune_min_damage\":" << (rules.immuneMinDamage ? "true" : "false")
				<< ",\"critical_low_byte\":" << (rules.criticalLowByte ? "true" : "false")
				<< ",\"damage_wraparound\":" << (rules.damageWraparound ? "true" : "false") << "}";
		} else {
			out << "{\"error\":\"unknown query\"}";
		}
		std::cout << out.str() << std::endl;
	}
	return 0;
}
