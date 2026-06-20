import os
import re
import json
import PyPDF2
import requests
from flask import Flask, request, jsonify
from flask_cors import CORS
from serpapi import GoogleSearch
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
CORS(app)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_URL = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={GEMINI_API_KEY}"

def call_gemini(prompt):
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    res = requests.post(GEMINI_URL, json=payload)
    data = res.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]

def extract_text_from_pdf(file):
    reader = PyPDF2.PdfReader(file)
    text = ""
    for page in reader.pages:
        extracted = page.extract_text()
        if extracted:
            text += extracted + "\n"
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = text.strip()
    print("=== EXTRACTED PDF TEXT ===")
    print(text[:1000])
    print("==========================")
    return text

def extract_skills_with_ai(cv_text):
    try:
        prompt = f"""You are an expert CV parser. This is raw text extracted from a resume PDF.

Your job is to read it carefully and extract ONLY genuine professional/technical skills.

RULES:
- skills: Real skills only — programming languages, tools, software, soft skills like Leadership, Communication. Absolutely NO names, cities, dates, college names, or random words.
- role_interests: 1-2 internship roles this person is best suited for
- experience_level: "fresher" for students, "junior" for 0-2 years, "mid" for 2+ years
- domains: pick ONE — Software, Data Science, Marketing, Design, Finance, Mechanical, Civil, Electrical, General
- education: their degree and field e.g. "B.Tech Computer Science"
- job_title: the single best internship job title to search for this person e.g. "python developer intern"

CV Text:
{cv_text[:4000]}

Reply with ONLY this JSON, nothing else:
{{
  "skills": [],
  "role_interests": [],
  "experience_level": "fresher",
  "domains": ["General"],
  "education": "",
  "job_title": ""
}}"""

        raw = call_gemini(prompt)
        raw = re.sub(r"```json|```", "", raw).strip()
        parsed = json.loads(raw)
        print("=== GEMINI EXTRACTED ===")
        print(parsed)
        print("========================")
        return parsed

    except Exception as e:
        print("AI extraction error:", e)
        return {
            "skills": ["Communication", "MS Office"],
            "role_interests": ["General Intern"],
            "experience_level": "fresher",
            "domains": ["General"],
            "education": "Unknown",
            "job_title": "fresher internship India"
        }

def search_internships(profile):
    job_title = profile.get("job_title", "fresher internship")

    queries = [
        f'site:internshala.com {job_title} internship apply',
        f'site:linkedin.com/jobs {job_title} internship India',
        f'site:naukri.com {job_title} internship freshers',
        f'site:indeed.co.in {job_title} internship',
    ]

    jobs = []
    for query in queries:
        try:
            search = GoogleSearch({
                "q": query,
                "api_key": os.getenv("SERPAPI_KEY"),
                "num": 4
            })
            results = search.get_dict()
            for r in results.get("organic_results", []):
                link = r.get("link", "#")
                if any(skip in link for skip in ["youtube", "facebook", "twitter", "instagram", "news", "blog", "article"]):
                    continue
                jobs.append({
                    "title": r.get("title", "Internship"),
                    "link": link,
                    "description": r.get("snippet", ""),
                    "source": r.get("displayed_link", ""),
                    "date": r.get("date", ""),
                })
        except Exception as e:
            print("Search error:", e)

    seen = set()
    unique_jobs = []
    for job in jobs:
        if job["link"] not in seen:
            seen.add(job["link"])
            unique_jobs.append(job)

    return unique_jobs[:12]

def score_and_rank(jobs, profile):
    if not jobs:
        return []
    try:
        jobs_summary = "\n".join(
            f"{i+1}. Title: {j['title']} | Source: {j['source']} | Desc: {j['description'][:120]}"
            for i, j in enumerate(jobs)
        )
        prompt = f"""Rank these internships for this candidate.

Candidate:
- Skills: {', '.join(profile.get('skills', []))}
- Role Interests: {', '.join(profile.get('role_interests', []))}
- Domain: {', '.join(profile.get('domains', []))}
- Level: {profile.get('experience_level', 'fresher')}

Internships:
{jobs_summary}

Return ONLY a JSON array (no markdown):
[
  {{"index": 1, "score": 92, "match_reason": "Matches React and Node.js skills", "tags": ["React", "Full Stack"]}},
  ...
]
Score 0-100. Include all {len(jobs)} items."""

        raw = call_gemini(prompt)
        raw = re.sub(r"```json|```", "", raw).strip()
        scores = json.loads(raw)
        score_map = {s["index"] - 1: s for s in scores}
        for i, job in enumerate(jobs):
            meta = score_map.get(i, {})
            job["score"] = meta.get("score", 50)
            job["match_reason"] = meta.get("match_reason", "General match")
            job["tags"] = meta.get("tags", [])
        jobs.sort(key=lambda x: x.get("score", 0), reverse=True)
        return jobs
    except Exception as e:
        print("Scoring error:", e)
        for job in jobs:
            job["score"] = 70
            job["match_reason"] = "Based on your profile"
            job["tags"] = profile.get("skills", [])[:2]
        return jobs

@app.route("/")
def home():
    return "Internship Recommender API v2 running!"

@app.route("/recommend", methods=["POST"])
def recommend():
    try:
        file = request.files.get("cv")
        if not file:
            return jsonify({"error": "No CV file uploaded"}), 400
        text = extract_text_from_pdf(file)
        if not text:
            return jsonify({"error": "Could not read PDF. Make sure it's not scanned."}), 400
        profile = extract_skills_with_ai(text)
        jobs = search_internships(profile)
        ranked_jobs = score_and_rank(jobs, profile)
        return jsonify({"profile": profile, "results": ranked_jobs, "total": len(ranked_jobs)})
    except Exception as e:
        print("RECOMMEND ERROR:", str(e))
        return jsonify({"error": str(e)}), 500

if __name__ == "__main__":
    app.run(debug=True)