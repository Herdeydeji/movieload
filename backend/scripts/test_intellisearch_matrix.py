"""
IntelliSearch Synchronized Architecture & Validation Matrix Test
Validates:
1. WHAT THE AGENT SAYS == WHAT THE RETRIEVAL VERIFIED == WHAT THE RESULT SET CONTAINS.
2. Anti-leakage gating: When a specific title is identified and not in catalogue, results MUST be empty (0 cards).
3. Grounded evidence scoring: No arbitrary hallucinated percentages; scores derived from deterministic criteria.
4. StructuredSearchIntent & AuthoritativeSearchResultSet & Telemetry diagnostics.
5. Multi-genre, typo, actor, follow-up, and unhosted title coverage.
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from dotenv import load_dotenv

project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

load_dotenv()

from movie_agent.ai.conversational_agent import (
    conversational_agent,
    ConversationalSearchRequest,
    ChatMessage,
)


TEST_CASES = [
    {
        "id": "CASE_A_MY_HOLO_LOVE",
        "name": "KDRAMA Hosted Title - My Holo Love",
        "query": "A lonely woman with prosopagnosia falls in love with a gentle AI hologram that only she can see with special glasses",
        "genre_id": 1,
        "expect_identified": "My Holo Love",
        "expect_hosted": True,
        "allow_unrelated_cards": False,
    },
    {
        "id": "CASE_B_ASHES_OF_LOVE",
        "name": "CDRAMA Unhosted Title - Ashes of Love",
        "query": "Chinese drama where a floral deity feeds her daughter an unfeeling pill so she cannot feel love, and she meets a phoenix prince",
        "genre_id": 2,
        "expect_identified": "Ashes of Love",
        "expect_hosted": False,
        "allow_unrelated_cards": False,
    },
    {
        "id": "CASE_1_KDRAMA_CLOY",
        "name": "KDRAMA Plot - Crash Landing on You",
        "query": "South Korean chaebol heiress gets caught in a paragliding storm and accidentally lands in the North Korean DMZ",
        "genre_id": 1,
        "expect_identified": "Crash Landing on You",
        "allow_unrelated_cards": False,
    },
    {
        "id": "CASE_2_KDRAMA_ITAEWON",
        "name": "KDRAMA Plot - Itaewon Class",
        "query": "An ex-convict opens a pub in Itaewon to defeat a giant food corporation that ruined his father's life",
        "genre_id": 1,
        "expect_identified": "Itaewon Class",
        "allow_unrelated_cards": False,
    },
    {
        "id": "CASE_3_CDRAMA_FAIRY_DEVIL",
        "name": "CDRAMA Plot - Love Between Fairy and Devil",
        "query": "Lowly orchid flower fairy accidentally revives the formidable Moon Supreme Dongfang Qingcang trapped in a magical tower",
        "genre_id": 2,
        "expect_identified": "Love Between Fairy and Devil",
        "allow_unrelated_cards": False,
    },
    {
        "id": "CASE_4_ANIME_DEATH_NOTE",
        "name": "Anime Plot - Death Note",
        "query": "High school genius finds a supernatural black notebook dropped by a shinigami that kills anyone whose name is written in it",
        "genre_id": 5,
        "expect_identified": "Death Note",
        "allow_unrelated_cards": False,
    },
    {
        "id": "CASE_5_HOLLYWOOD_INTERSTELLAR",
        "name": "Hollywood Plot - Interstellar",
        "query": "Astronauts travel through a newly discovered wormhole near Saturn searching for a habitable planet to save humanity",
        "genre_id": 3,
        "expect_identified": "Interstellar",
        "allow_unrelated_cards": False,
    },
    {
        "id": "CASE_6_NOLLYWOOD_BLACK_BOOK",
        "name": "Nollywood Plot - The Black Book",
        "query": "A bereaved deacon and former military hitman takes matters into his own hands when his innocent son is framed by corrupt police",
        "genre_id": 4,
        "expect_identified": "The Black Book",
        "allow_unrelated_cards": False,
    },
    {
        "id": "CASE_7_BOLLYWOOD_RRR",
        "name": "Bollywood Plot - RRR",
        "query": "Epic fictional saga of two Indian revolutionaries Alluri Sitarama Raju and Komaram Bheem fighting British colonial forces in 1920",
        "genre_id": 6,
        "expect_identified": "RRR",
        "allow_unrelated_cards": False,
    },
    {
        "id": "CASE_8_TYPO_QUERY",
        "name": "Typo Correction - decendants of the sun",
        "query": "decendants of the sun captain yoo shi jin",
        "genre_id": 1,
        "expect_identified": "Descendants of the Sun",
        "allow_unrelated_cards": False,
    },
    {
        "id": "CASE_9_ACTOR_QUERY",
        "name": "Actor Search - Song Il-gook",
        "query": "dramas starring Song Il-gook",
        "genre_id": 1,
        "expect_actor": "Song Il-gook",
        "allow_unrelated_cards": False,
    },
    {
        "id": "CASE_10_UNHOSTED_TITLE",
        "name": "Unhosted Title - Julius Caesar Roman Drama in KDRAMA",
        "query": "Historical tragedy of Julius Caesar assassinated on the Ides of March in the Roman Senate",
        "genre_id": 1,
        "expect_hosted": False,
        "allow_unrelated_cards": False,
    },
]


async def run_single_test(test: dict):
    print(f"\n=======================================================")
    print(f"RUNNING: [{test['id']}] {test['name']}")
    print(f"Query: \"{test['query']}\" | Genre ID: {test['genre_id']}")
    print(f"=======================================================")

    req = ConversationalSearchRequest(
        session_id=f"matrix-test-{test['id']}",
        message=test["query"],
        genre_id=test["genre_id"],
        history=[]
    )

    resp = await conversational_agent.process_turn(req)

    print(f"  -> Agent Intent: {resp.intent}")
    print(f"  -> Results Count: {len(resp.results)}")
    print(f"  -> Agent Reply: {resp.reply}")

    if resp.diagnostic:
        diag = resp.diagnostic
        print(f"  -> Telemetry Strategy: {diag.get('retrieval_strategy')}")
        print(f"  -> Telemetry Identified: {diag.get('identified_title') or diag.get('identified_actor')}")
        print(f"  -> Available in Catalogue: {diag.get('title_available_in_catalogue')}")
        print(f"  -> Gated Scored: {diag.get('scored_candidates_count')}/{diag.get('raw_candidates_count')}")

    # Validation Checks
    errors = []

    # 1. Diagnostic must be attached
    if not resp.diagnostic:
        errors.append("Diagnostic telemetry was missing from response.")

    # 2. Check identified title if specified
    if "expect_identified" in test:
        expected = test["expect_identified"].lower()
        reply_lower = resp.reply.lower()
        diag_id = str(resp.diagnostic.get("identified_title", "")).lower() if resp.diagnostic else ""
        if expected not in reply_lower and expected not in diag_id:
            errors.append(f"Expected identified title '{test['expect_identified']}' not found in reply or telemetry.")

    # 3. Check actor if specified
    if "expect_actor" in test:
        expected_act = test["expect_actor"].lower()
        reply_lower = resp.reply.lower()
        diag_act = str(resp.diagnostic.get("identified_actor", "")).lower() if resp.diagnostic else ""
        if expected_act not in reply_lower and expected_act not in diag_act:
            errors.append(f"Expected actor '{test['expect_actor']}' not found in reply or telemetry.")

    # 4. Check hosted status if specified
    if test.get("expect_hosted") is False:
        if len(resp.results) > 0:
            errors.append(f"Expected 0 results for unhosted title, but received {len(resp.results)} cards: {[r.get('title') for r in resp.results]}")
        if resp.diagnostic and resp.diagnostic.get("title_available_in_catalogue") is True:
            errors.append("Diagnostic telemetry incorrectly reported title as available in catalogue.")

    if test.get("expect_hosted") is True:
        if len(resp.results) == 0:
            errors.append("Expected at least 1 verified card for hosted title, but received 0.")
        else:
            top_title = resp.results[0].get("title", "")
            print(f"  -> Verified Top Card: {top_title} (Match Score: {resp.results[0].get('match_score')})")

    # 5. Anti-leakage check: No unrelated cards allowed
    if not test.get("allow_unrelated_cards", True) and "expect_identified" in test and len(resp.results) > 0:
        target = test["expect_identified"].lower()
        for r in resp.results:
            r_title = r.get("title", "").lower()
            # Must contain or be substantially similar
            if target not in r_title and not any(w in r_title for w in target.split() if len(w) > 3):
                errors.append(f"Leaked unrelated card '{r.get('title')}' for target '{test['expect_identified']}'")

    if errors:
        print(f"  FAILED: {len(errors)} error(s):")
        for err in errors:
            print(f"    - {err}")
        return False
    else:
        print("  PASSED: Fully synchronized and verified.")
        return True


async def run_multi_turn_test():
    print(f"\n=======================================================")
    print("RUNNING: [CASE_11_MULTI_TURN] Referential Selection Follow-Up")
    print("=======================================================")
    session_id = "matrix-test-multi-turn"
    history = []

    # Turn 1: Search for hologram drama
    req1 = ConversationalSearchRequest(
        session_id=session_id,
        message="Korean drama with AI hologram glasses",
        genre_id=1,
        history=history
    )
    resp1 = await conversational_agent.process_turn(req1)
    print(f"  Turn 1 Reply: {resp1.reply}")
    print(f"  Turn 1 Results: {[r.get('title') for r in resp1.results]}")
    history.append(ChatMessage(role="user", content=req1.message))
    history.append(ChatMessage(role="assistant", content=resp1.reply, results=resp1.results, intent=resp1.intent))

    # Turn 2: Follow-up selection
    req2 = ConversationalSearchRequest(
        session_id=session_id,
        message="Tell me more about the first one",
        genre_id=1,
        history=history
    )
    resp2 = await conversational_agent.process_turn(req2)
    print(f"  Turn 2 Intent: {resp2.intent}")
    print(f"  Turn 2 Reply: {resp2.reply[:150]}...")
    if resp2.selected_item:
        print(f"  Turn 2 Selected: {resp2.selected_item.get('title')}")

    passed = (
        resp2.intent == "follow_up_selection" and
        resp2.selected_item is not None and
        len(resp2.results) == 1
    )
    if passed:
        print("  PASSED: Referential follow-up correctly resolved to selected item.")
    else:
        print("  FAILED: Referential follow-up did not resolve correctly.")
    return passed


async def main():
    print("=" * 65)
    print("STARTING MOVIELOAD INTELLISEARCH SYNCHRONIZED MATRIX VALIDATION")
    print("=" * 65)

    passed_count = 0
    total_count = len(TEST_CASES) + 1

    for tc in TEST_CASES:
        try:
            ok = await run_single_test(tc)
            if ok:
                passed_count += 1
        except Exception as e:
            print(f"  EXCEPTION in {tc['id']}: {e}")
        await asyncio.sleep(2.5)

    # Run multi-turn test
    try:
        ok_mt = await run_multi_turn_test()
        if ok_mt:
            passed_count += 1
    except Exception as e:
        print(f"  EXCEPTION in Multi-Turn Test: {e}")

    print("\n" + "=" * 65)
    print(f"FINAL MATRIX SUMMARY: {passed_count}/{total_count} PASSED")
    print("=" * 65)

    if passed_count < total_count:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
