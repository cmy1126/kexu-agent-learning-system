"""Student uploads, teacher homework analysis, and administrator membership."""
import os
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
TEST_DIR = Path(tempfile.mkdtemp(prefix="kexu-roles-"))
os.environ["KEXU_DATABASE_URL"] = os.environ.get(
    "KEXU_TEST_DATABASE_URL", f"sqlite:///{(TEST_DIR / 'test.sqlite3').as_posix()}")

from fastapi.testclient import TestClient
from app.main import app
from app.database import engine
from app.quality import evaluate_result


def main():
    with TestClient(app) as client:
        def register(name):
            response = client.post('/api/auth/register', json={
                'username': name, 'email': name + '@example.net', 'password': 'test123456'})
            assert response.status_code == 201, response.text
            data = response.json()
            return data['user']['id'], {'Authorization': 'Bearer ' + data['token']}

        admin_id, admin = register('roles_admin')
        teacher_id, teacher = register('roles_teacher')
        student_id, student = register('roles_student')
        other_id, other = register('roles_other')
        assert client.put(f'/api/admin/users/{teacher_id}/role', headers=admin,
                          json={'role': 'teacher'}).status_code == 200
        course_id = client.get('/api/bootstrap', headers=teacher).json()['course']['id']
        assert client.post(f'/api/courses/{course_id}/members', headers=teacher,
                           json={'user_id': student_id}).status_code == 403
        assert client.post(f'/api/courses/{course_id}/members', headers=student,
                           json={'user_id': other_id}).status_code == 403
        for uid in (student_id, other_id):
            assert client.post(f'/api/courses/{course_id}/members', headers=admin,
                               json={'user_id': uid}).status_code == 201
        assert client.put(f'/api/courses/{course_id}/active', headers=student).status_code == 200
        assert client.put(f'/api/courses/{course_id}/active', headers=other).status_code == 200
        text = '互斥访问要求同一时刻只有一个进程进入临界区。信号量可用于进程同步和互斥。'
        pasted = client.post('/api/materials', headers=student,
                             json={'name': 'student.txt', 'content': text})
        assert pasted.status_code == 200, pasted.text
        uploaded = client.post('/api/materials', headers=student,
                               files={'file': ('student.txt', text.encode(), 'text/plain')})
        assert uploaded.status_code == 200, uploaded.text
        own_id = uploaded.json()['item']['id']
        assert client.delete(f'/api/materials/{own_id}', headers=other).status_code == 403
        assert client.delete(f'/api/materials/{own_id}', headers=student).status_code == 200

        question = {'question': '互斥访问的要求是什么？', 'knowledge_point': '进程互斥',
                    'question_type': 'single', 'options': ['一个进程进入', '所有进程同时进入'],
                    'answer': 'A', 'explanation': '同一时刻只能有一个进程进入临界区。'}
        assert client.post(f'/api/courses/{course_id}/questions', headers=student,
                           json=question).status_code == 403
        created = client.post(f'/api/courses/{course_id}/questions', headers=teacher, json=question)
        assert created.status_code == 201, created.text
        question_id = created.json()['question']['id']
        public = client.get(f'/api/courses/{course_id}/questions?include_answers=true', headers=student).json()['items'][0]
        assert 'answer' not in public and 'explanation' not in public
        assert client.get(f'/api/courses/{course_id}/quiz/analysis', headers=student).status_code == 403
        submitted = client.post(f'/api/courses/{course_id}/quiz/submit', headers=student,
                                json={'answers': {str(question_id): 'B'}})
        assert submitted.status_code == 201, submitted.text
        analysis = client.get(f'/api/courses/{course_id}/quiz/analysis', headers=teacher)
        assert analysis.status_code == 200, analysis.text
        report = analysis.json()
        assert report['submitted_count'] == 1 and report['pending_count'] == 1
        learner = next(s for s in report['students'] if s['id'] == student_id)
        assert learner['accuracy'] == 0 and learner['weak_points'][0]['knowledge_point'] == '进程互斥'
        assert learner['answers'][0]['submitted_answer'] == 'B'
        short = client.post(f'/api/courses/{course_id}/questions', headers=teacher, json={
            'question': '解释临界区互斥访问。', 'knowledge_point': '进程互斥',
            'question_type': 'short', 'answer': '同一时刻一个进程进入临界区',
            'explanation': '应结合资源访问条件复核学生表达。'})
        assert short.status_code == 201, short.text
        short_id = short.json()['question']['id']
        second = client.post(f'/api/courses/{course_id}/quiz/submit', headers=student,
            json={'answers': {str(question_id): 'A', str(short_id): '任何时刻仅一进程进入'}})
        assert second.status_code == 201, second.text
        assert second.json()['total'] == 1 and second.json()['score'] == 1
        assert second.json()['manual_review_count'] == 1 and short_id not in second.json()['wrong_question_ids']
        updated_report = client.get(f'/api/courses/{course_id}/quiz/analysis', headers=teacher).json()
        latest_student = next(s for s in updated_report['students'] if s['id'] == student_id)
        assert latest_student['accuracy'] == 100 and latest_student['submission_count'] == 2
        assert not latest_student['weak_points']
        assert client.delete(f'/api/courses/{course_id}/members/{student_id}', headers=teacher).status_code == 403
        assert client.delete(f'/api/courses/{course_id}/members/{student_id}', headers=admin).status_code == 200
        assert client.get(f'/api/courses/{course_id}/questions', headers=student).status_code == 403
        assert client.delete(f'/api/questions/{question_id}', headers=teacher).status_code == 409

    empty = evaluate_result({})
    assert not empty['passed'] and empty['checks']['all_items_cited'] is False
    fallback = evaluate_result({'generation_mode': 'local_fallback', 'sources': 1,
        **{group: [{'source': 'source.pdf', 'content': '短句'}] for group in
           ['notes', 'knowledge', 'difficulty', 'outline', 'exercises']}})
    assert not fallback['passed'] and fallback['score'] < 100
    print('ROLES_HOMEWORK_OK: student upload, permission boundaries, teacher analysis, admin removal, quality checks')


if __name__ == '__main__':
    try:
        main()
    finally:
        engine.dispose()
        shutil.rmtree(TEST_DIR, ignore_errors=True)
