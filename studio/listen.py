import httpx,os,base64,json
client=httpx.Client(headers={'x-goog-api-key':os.environ['GEMINI_API_KEY']},timeout=45)
def post(ep,data):
 r=client.post('https://generativelanguage.googleapis.com/'+ep,json=data)
 r.raise_for_status()
 return r.json()
