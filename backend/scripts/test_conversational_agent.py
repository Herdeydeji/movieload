import asyncio
import json
import os
import sys
from dotenv import load_dotenv
load_dotenv()

from movie_agent.ai.conversational_agent import (
    conversational_agent,
    ConversationalSearchRequest,
    ChatMessage,
)

async def test_conversation():
    session_id = "test-session-1"
    history = []

    print("\n=======================================================")
    print("TURN 1: Plot description without title")
    print("User: 'Find movies about astronauts traveling through a wormhole to save humanity'")
    print("=======================================================")
    req1 = ConversationalSearchRequest(
        session_id=session_id,
        message="Find movies about astronauts traveling through a wormhole to save humanity",
        genre_id=0,
        history=history
    )
    resp1 = await conversational_agent.process_turn(req1)
    print(f"Agent Intent: {resp1.intent}")
    print(f"Agent Steps: {[s.label for s in resp1.steps]}")
    print(f"Agent Reply: {resp1.reply}")
    print(f"Results Count: {len(resp1.results)}")
    for i, r in enumerate(resp1.results[:3]):
        print(f"  #{i+1}: [{r.get('genre')}] {r.get('title')} ({r.get('year')}) - Score: {r.get('match_score')}")
        print(f"       Overview: {str(r.get('overview'))[:120]}...")

    # Record turn 1 in history
    history.append(ChatMessage(role="user", content=req1.message))
    history.append(ChatMessage(role="assistant", content=resp1.reply, results=resp1.results, intent=resp1.intent))

    print("\n=======================================================")
    print("TURN 2: Follow-up selection ('the first one')")
    print("User: 'tell me more about the first one'")
    print("=======================================================")
    req2 = ConversationalSearchRequest(
        session_id=session_id,
        message="tell me more about the first one",
        genre_id=0,
        history=history
    )
    resp2 = await conversational_agent.process_turn(req2)
    print(f"Agent Intent: {resp2.intent}")
    print(f"Agent Steps: {[s.label for s in resp2.steps]}")
    print(f"Agent Reply:\n{resp2.reply}")
    if resp2.selected_item:
        print(f"Selected Item: {resp2.selected_item.get('title')} (URL: {resp2.selected_item.get('url')})")

    # Record turn 2 in history
    history.append(ChatMessage(role="user", content=req2.message))
    history.append(ChatMessage(role="assistant", content=resp2.reply, results=resp2.results, selected_item=resp2.selected_item))

    print("\n=======================================================")
    print("TURN 3: Historical Plot Description (Hae Mo Su / Jumong)")
    print("User: 'korean drama where general hae mo su is leader of refugees against han nation and his son continues his legacy'")
    print("=======================================================")
    req3 = ConversationalSearchRequest(
        session_id=session_id,
        message="korean drama where general hae mo su is leader of refugees against han nation and his son continues his legacy",
        genre_id=0,
        history=[]
    )
    resp3 = await conversational_agent.process_turn(req3)
    print(f"Agent Intent: {resp3.intent}")
    print(f"Agent Reply:\n{resp3.reply}")
    print(f"Results Count: {len(resp3.results)}")
    for i, r in enumerate(resp3.results[:3]):
        print(f"  #{i+1}: [{r.get('genre')}] {r.get('title')} ({r.get('year')}) - Score: {r.get('match_score')}")

if __name__ == "__main__":
    asyncio.run(test_conversation())
