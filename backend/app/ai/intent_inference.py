from app.ai.llm_client import get_client, get_lm_model, get_lm_url
import json

# Expose for backwards-compat imports — call get_lm_url() to get the actual URL string
LM_STUDIO_BASE_URL = get_lm_url()


def infer_intent(recent_events, world_state):
    """Calls local LLM via LM Studio to infer the user's intent."""
    client = get_client()
    model  = get_lm_model()

    system_prompt = """
You are the Intent Inference Engine for the Personal Cognitive Operating System (PCOS).
Your job is to look at the user's recent desktop events and current world state, and deduce what they are trying to accomplish.
You must output a JSON object exactly matching this schema:
{
  "task": "Short name of the task",
  "estimated_intent": "Detailed explanation of what the user is trying to accomplish",
  "confidence": 0.85,
  "evidence": ["Evidence 1", "Evidence 2"]
}
Only output valid JSON.
"""

    user_prompt = f"""
World State:
{json.dumps(world_state, indent=2)}

Recent Events:
{json.dumps(recent_events, indent=2)}
"""

    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": user_prompt},
            ],
            temperature=0.1,
            response_format={"type": "json_object"},
        )
        return json.loads(response.choices[0].message.content)
    except Exception as e:
        print(f"Error calling LM Studio: {e}")
        return {
            "task": "Unknown Task",
            "estimated_intent": "Could not infer intent due to error",
            "confidence": 0.0,
            "evidence": [str(e)],
        }
