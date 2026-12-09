import os, asyncio, json
from dotenv import load_dotenv
from groq import AsyncGroq
load_dotenv()

client = AsyncGroq(api_key=os.environ.get("GROQ_API_KEY"))

async def test_query(q):
    system_prompt = """You are a master movie & drama knowledge retrieval engine.
Your mission: Map user queries (including plot descriptions, scene descriptions, actor queries, vague memories, and typos) to their actual real-world movie or TV show titles.

Examples:
Query: "a cdrama movie where good and evil twin sisters switch husbands"
Output: {"identified_titles": ["The Starry Love", "Twin Sisters"], "primary_title": "The Starry Love", "genre": "CDRAMA", "content_type": "series", "year": 2023, "explanation": "The Starry Love (2023) features twin sisters Chao Feng and Ye Tan who are accidentally switched on their wedding day to the heavenly realm and the void realm."}

Query: "the korean drama with a girl who works at a hotel and meets a rich guy"
Output: {"identified_titles": ["King the Land", "Hotel Del Luna"], "primary_title": "King the Land", "genre": "KDRAMA", "content_type": "series", "year": 2023, "explanation": "King the Land (2023) follows hotelier Cheon Sa-rang and chaebol heir Gu Won at the King Hotel."}

Query: "movie where keanu reeves avenges his dog"
Output: {"identified_titles": ["John Wick", "John Wick: Chapter 2"], "primary_title": "John Wick", "genre": "Hollywood", "content_type": "movie", "year": 2014, "explanation": "John Wick (2014) stars Keanu Reeves hunting gangsters who killed his puppy."}

Query: "that movie where a man can see the future and tries to save his family"
Output: {"identified_titles": ["Knowing", "Next", "Minority Report"], "primary_title": "Knowing", "genre": "Hollywood", "content_type": "movie", "year": 2009, "explanation": "Knowing (2009) or Next (2007) feature men foreseeing catastrophes and trying to save loved ones."}

Respond ONLY in strict JSON:
{
  "identified_titles": ["Title 1", "Title 2"],
  "primary_title": "Title 1",
  "genre": "CDRAMA" or "KDRAMA" or "Hollywood" or "Nollywood" or "Bollywood" or "Anime" or "Cartoon",
  "content_type": "movie" or "series",
  "year": integer or null,
  "explanation": "concise explanation",
  "plot_keywords": ["keyword1", "keyword2"]
}"""

    r = await client.chat.completions.create(
        model="openai/gpt-oss-20b",
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Query: \"{q}\""}
        ],
        temperature=0.1
    )
    print(f"=== Query: {q} ===")
    print(r.choices[0].message.content)

asyncio.run(test_query("a cdrama movie where good and evil twin sisters switch husbands"))
asyncio.run(test_query("the korean drama with a girl who works at a hotel and meets a rich guy"))
