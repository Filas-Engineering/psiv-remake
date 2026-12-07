// Plays a vehicle battle many times in the rules core with the converted data, one fixed command every round, and
// prints the outcomes, for comparison with the original's logged vehicle battles (battlelog.py vehicle_* scenarios).
//
//   clang++ -std=c++17 -O1 -Icore/include tools/import/verify/vehicle_sim.cpp core/build/librules.a -o OUT
//   OUT DATA_DIR VEHICLE ENCOUNTER COMMAND BATTLES
//
// COMMAND is `attack` or a skill id of the vehicle. One JSON line: wins, losses, rounds per battle, the mean damage the
// vehicle took per enemy hit and dealt per hit.
#include "rules/battle.h"
#include "rules/database.h"
#include "rules/loader.h"
#include "rules/progression.h"
#include "rules/setup.h"

#include <iostream>
#include <string>

using namespace rules;

int main(int argc, char** argv) {
	if (argc < 6) {
		std::cerr << "usage: vehicle_sim DATA_DIR VEHICLE ENCOUNTER COMMAND BATTLES\n";
		return 2;
	}
	Result<Database> loaded = loadDatabaseFromDirectory(argv[1]);
	if (!loaded.ok()) {
		std::cerr << loaded.error << "\n";
		return 1;
	}
	const Database& db = *loaded.value;
	const std::string vehicle = argv[2], encounter = argv[3], command = argv[4];
	const int battles = std::stoi(argv[5]);
	int wins = 0, losses = 0, other = 0;
	long rounds = 0, taken = 0, takenHits = 0, dealt = 0, dealtHits = 0;
	for (int n = 0; n < battles; ++n) {
		BattleSetup setup;
		for (const std::string& id : db.lineup) {
			setup.party.push_back(makePartyMember(db, db.characters.at(id), 30));
		}
		setup.flags.vehicleBattle = true;
		setup.vehicle = vehicle;
		setup.seed = 1000 + n;
		if (std::string err = useEncounter(setup, db, encounter); !err.empty()) {
			std::cerr << err << "\n";
			return 1;
		}
		ComboLog log;
		Result<Battle> made = Battle::create(db, setup, &log);
		if (!made.ok()) {
			std::cerr << made.error << "\n";
			return 1;
		}
		Battle& battle = *made.value;
		const int v = battle.partyCount() - 1;
		int r = 0;
		while (battle.outcome() == Outcome::Ongoing && r < 50) {
			++r;
			battle.setCommand(v, command == "attack" ? Command::attack(-1) : Command::ability(command, -1));
			for (const Event& e : battle.resolveRound()) {
				if (e.type != EventType::DamageDealt) {
					continue;
				}
				if (e.target == v) {
					taken += e.amount;
					++takenHits;
				} else if (e.actor == v) {
					dealt += e.amount;
					++dealtHits;
				}
			}
		}
		rounds += r;
		wins += battle.outcome() == Outcome::Victory;
		losses += battle.outcome() == Outcome::Defeat;
		other += battle.outcome() != Outcome::Victory && battle.outcome() != Outcome::Defeat;
	}
	std::cout << "{\"wins\":" << wins << ",\"losses\":" << losses << ",\"other\":" << other << ",\"rounds\":"
		<< static_cast<double>(rounds) / battles << ",\"taken_per_hit\":" << (takenHits ? static_cast<double>(taken) / takenHits : 0)
		<< ",\"dealt_per_hit\":" << (dealtHits ? static_cast<double>(dealt) / dealtHits : 0) << "}" << std::endl;
	return 0;
}
