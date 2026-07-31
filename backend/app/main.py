import os
from datetime import datetime, timedelta
from typing import Literal
from dotenv import load_dotenv
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordBearer
from jose import jwt, JWTError
from passlib.context import CryptContext
from pydantic import BaseModel, EmailStr, Field
from pymongo import MongoClient
from bson import ObjectId

load_dotenv()
client = MongoClient(os.environ['MONGO_URI'], serverSelectionTimeoutMS=8000)
db = client.get_database()
SECRET_KEY = os.environ['JWT_SECRET']; ALGORITHM = 'HS256'
pwd = CryptContext(schemes=['bcrypt'], deprecated='auto')
oauth = OAuth2PasswordBearer(tokenUrl='/api/auth/login')

app = FastAPI(title='StudyMate AI API', version='1.0.0')
app.add_middleware(CORSMiddleware, allow_origins=['http://localhost:5173','http://127.0.0.1:5173'], allow_credentials=True, allow_methods=['*'], allow_headers=['*'])

class Register(BaseModel): name:str; email:EmailStr; password:str=Field(min_length=8); college:str=''; course:str=''; year:str=''
class Login(BaseModel): email:EmailStr; password:str
class SubjectIn(BaseModel): name:str; description:str=''; difficulty:Literal['Easy','Medium','Hard']='Medium'; priority:int=Field(ge=1,le=5,default=3); current_score:float=0; target_score:float=80; exam_date:str=''; weekly_hours:float=4
class TaskIn(BaseModel): title:str; topic:str=''; date:str=''; start_time:str=''; end_time:str=''; status:str='Pending'; priority:int=3; subject_id:str|None=None
class PlanIn(BaseModel): available_hours:float=Field(gt=0,le=12); preferred_start:str='18:00'; session_minutes:int=45

def serialize(doc):
    doc['id']=str(doc.pop('_id')); return doc
def issue(user): return jwt.encode({'sub':str(user['_id']),'exp':datetime.utcnow()+timedelta(days=30)},SECRET_KEY,algorithm=ALGORITHM)
def current_user(token:str=Depends(oauth)):
    try: user_id=jwt.decode(token,SECRET_KEY,algorithms=[ALGORITHM])['sub']; user=db.users.find_one({'_id':ObjectId(user_id)})
    except (JWTError,ValueError): user=None
    if not user: raise HTTPException(401,'Invalid session')
    return user
def owned(collection,item_id,user):
    try: item=db[collection].find_one({'_id':ObjectId(item_id),'user_id':str(user['_id'])})
    except: item=None
    if not item: raise HTTPException(404,f'{collection[:-1].title()} not found')
    return item

@app.get('/api/health')
def health(): db.command('ping'); return {'status':'ok','database':'mongodb','ai':'mock'}
@app.post('/api/auth/register',status_code=201)
def register(data:Register):
    if db.users.find_one({'email':data.email.lower()}): raise HTTPException(409,'Email already registered')
    user={**data.model_dump(exclude={'password'}),'email':data.email.lower(),'password_hash':pwd.hash(data.password),'created_at':datetime.utcnow()}
    user['_id']=db.users.insert_one(user).inserted_id
    return {'access_token':issue(user),'token_type':'bearer','user':{'id':str(user['_id']),'name':user['name'],'email':user['email']}}
@app.post('/api/auth/login')
def login(data:Login):
    user=db.users.find_one({'email':data.email.lower()})
    if not user or not pwd.verify(data.password,user['password_hash']): raise HTTPException(status.HTTP_401_UNAUTHORIZED,'Incorrect email or password')
    return {'access_token':issue(user),'token_type':'bearer','user':{'id':str(user['_id']),'name':user['name'],'email':user['email']}}
@app.get('/api/auth/me')
def me(user=Depends(current_user)): return {'id':str(user['_id']),'name':user['name'],'email':user['email'],'college':user.get('college',''),'course':user.get('course',''),'year':user.get('year','')}

@app.get('/api/subjects')
def get_subjects(user=Depends(current_user)): return [serialize(x) for x in db.subjects.find({'user_id':str(user['_id'])})]
@app.post('/api/subjects',status_code=201)
def add_subject(data:SubjectIn,user=Depends(current_user)):
    item={**data.model_dump(),'user_id':str(user['_id']),'created_at':datetime.utcnow()};item['_id']=db.subjects.insert_one(item).inserted_id;return serialize(item)
@app.put('/api/subjects/{item_id}')
def edit_subject(item_id:str,data:SubjectIn,user=Depends(current_user)):
    owned('subjects',item_id,user);db.subjects.update_one({'_id':ObjectId(item_id)},{'$set':data.model_dump()});return serialize(db.subjects.find_one({'_id':ObjectId(item_id)}))
@app.delete('/api/subjects/{item_id}',status_code=204)
def delete_subject(item_id:str,user=Depends(current_user)): owned('subjects',item_id,user);db.subjects.delete_one({'_id':ObjectId(item_id)})

@app.get('/api/tasks')
def get_tasks(user=Depends(current_user)): return [serialize(x) for x in db.tasks.find({'user_id':str(user['_id'])}).sort([('date',1),('start_time',1)])]
@app.post('/api/tasks',status_code=201)
def add_task(data:TaskIn,user=Depends(current_user)):
    item={**data.model_dump(),'user_id':str(user['_id']),'created_at':datetime.utcnow()};item['_id']=db.tasks.insert_one(item).inserted_id;return serialize(item)
@app.put('/api/tasks/{item_id}')
def edit_task(item_id:str,data:TaskIn,user=Depends(current_user)): owned('tasks',item_id,user);db.tasks.update_one({'_id':ObjectId(item_id)},{'$set':data.model_dump()});return serialize(db.tasks.find_one({'_id':ObjectId(item_id)}))
@app.delete('/api/tasks/{item_id}',status_code=204)
def delete_task(item_id:str,user=Depends(current_user)): owned('tasks',item_id,user);db.tasks.delete_one({'_id':ObjectId(item_id)})
@app.patch('/api/tasks/{item_id}/complete')
def complete_task(item_id:str,user=Depends(current_user)): owned('tasks',item_id,user);db.tasks.update_one({'_id':ObjectId(item_id)},{'$set':{'status':'Completed'}});return serialize(db.tasks.find_one({'_id':ObjectId(item_id)}))

@app.post('/api/planner/generate')
def planner(data:PlanIn,user=Depends(current_user)):
    subjects=list(db.subjects.find({'user_id':str(user['_id'])}))
    if not subjects: raise HTTPException(400,'Add at least one subject first')
    rank=sorted(subjects,key=lambda x:(100-x.get('current_score',0))*x.get('priority',3)*{'Easy':1,'Medium':2,'Hard':3}[x.get('difficulty','Medium')],reverse=True)
    start=datetime.strptime(data.preferred_start,'%H:%M');plan=[];minutes=int(data.available_hours*60)
    while minutes>=data.session_minutes:
        subject=rank[len(plan)%len(rank)];end=start+timedelta(minutes=data.session_minutes);plan.append({'subject':subject['name'],'topic':'Focused revision','start':start.strftime('%I:%M %p').lstrip('0'),'end':end.strftime('%I:%M %p').lstrip('0'),'minutes':data.session_minutes});start=end+timedelta(minutes=10);minutes-=data.session_minutes
    return {'plan':plan,'recommendation':f'Mock AI prioritised {rank[0]["name"]} using performance, difficulty and priority.'}
@app.get('/api/analytics/dashboard')
def dashboard(user=Depends(current_user)):
    tasks=list(db.tasks.find({'user_id':str(user['_id'])}));done=sum(x.get('status')=='Completed' for x in tasks);return {'today_progress':round(done/len(tasks)*100) if tasks else 0,'tasks_completed':done,'tasks_total':len(tasks),'streak':7,'study_hours':round(done*.75,1)}
@app.post('/api/ai/recommend')
def recommend(user=Depends(current_user)):
    subjects=list(db.subjects.find({'user_id':str(user['_id'])}))
    if not subjects:return {'message':'Add subjects to unlock your mock AI recommendations.'}
    weak=min(subjects,key=lambda x:x.get('current_score',0));return {'weak_subject':weak['name'],'recommended_hours':max(4,round((100-weak.get('current_score',0))/10)),'message':f'Mock AI: {weak["name"]} needs 45 extra minutes of practice for the next 5 days.'}
@app.post('/api/ai/chat')
def chat(payload:dict,user=Depends(current_user)):
    message=payload.get('message','').lower();reply='I can help you shape a focused study session today.'
    if 'exam' in message: reply='Prioritise the closest exam: review weak topics, then complete one timed practice set. I have added this to your recommended focus.'
    elif 'weak' in message: reply='Based on your mock AI profile, spend the next session on your lowest-scoring subject and use active recall.'
    db.chat_history.insert_one({'user_id':str(user['_id']),'message':payload.get('message',''),'reply':reply,'created_at':datetime.utcnow()});return {'reply':reply,'provider':'mock-ai'}
