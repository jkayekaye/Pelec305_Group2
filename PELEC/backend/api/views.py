from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.contrib.auth import update_session_auth_hash
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import RefreshToken
from django.db.models import Q, Avg, Count, Sum
from django.contrib.auth import logout
from django.utils import timezone
from datetime import timedelta
from django.db.models.functions import TruncMonth
from .serializers import UserSerializer, RegisterSerializer, SubjectSerializer, SubjectCreateSerializer, SubjectUpdateSerializer
from .models import User, FriendRequest, UserAward
from quiz.models import Quiz, Subject
from library.models import Lesson

try:
    from quiz.models import QuizAttempt
except ImportError:
    QuizAttempt = None

from django.core.mail import send_mail
from django.contrib.auth.tokens import default_token_generator
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.utils.encoding import force_bytes, force_str
from django.conf import settings


class LoginView(TokenObtainPairView):
    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        if response.status_code == 200:
            try:
                user = User.objects.get(username=request.data.get('username'))
                user.is_online = True
                user.save()

                user_data = UserSerializer(user).data
                if user.profile_picture:
                    user_data['profile_picture'] = request.build_absolute_uri(user.profile_picture.url)

                response.data['user'] = user_data
            except User.DoesNotExist:
                pass
        return response


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def post(self, request):
        try:
            request.user.is_online = False
            request.user.save()
            return Response({"message": "Logged out successfully"})
        except Exception as e:
            return Response({"error": str(e)}, status=400)


class RegisterView(APIView):
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.save()
            return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class PasswordResetRequestView(APIView):
    def post(self, request):
        email = request.data.get('email')
        if not email:
            return Response({"error": "Email is required"}, status=400)

        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            return Response({"message": "If an account with that email exists, we have sent a reset link."})

        token = default_token_generator.make_token(user)
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        frontend_url = getattr(settings, 'FRONTEND_URL', 'http://localhost:3000')
        reset_url = f"{frontend_url}/reset-password/{uid}/{token}"

        subject = "Password Reset Request"
        message = f"Hi {user.username},\n\nClick the link below to reset your password:\n{reset_url}\n\nIf you didn't request this, ignore this email."

        try:
            send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, [email])
        except Exception as e:
            print(f"Email Error: {e}")
            print(f"DEBUG RESET LINK: {reset_url}")

        return Response({"message": "If an account with that email exists, we have sent a reset link."})


class PasswordResetConfirmView(APIView):
    def post(self, request, uidb64, token):
        try:
            uid = force_str(urlsafe_base64_decode(uidb64))
            user = User.objects.get(pk=uid)
        except (User.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Invalid reset link"}, status=400)

        if default_token_generator.check_token(user, token):
            new_password = request.data.get('new_password')
            if not new_password or len(new_password) < 6:
                return Response({"error": "Password must be at least 6 characters"}, status=400)

            user.set_password(new_password)
            user.save()
            return Response({"message": "Password has been reset successfully"})
        else:
            return Response({"error": "Invalid or expired token"}, status=400)


class PublicProfileView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def get_quiz_visibility(self, quiz):
        if hasattr(quiz, 'visibility'):
            return getattr(quiz, 'visibility', 'public') or 'public'

        if hasattr(quiz, 'status'):
            value = str(getattr(quiz, 'status', 'public') or 'public').lower()
            if value in ['public', 'private', 'friends']:
                return value

        if hasattr(quiz, 'is_private'):
            return 'private' if getattr(quiz, 'is_private', False) else 'public'

        if hasattr(quiz, 'is_public'):
            return 'public' if getattr(quiz, 'is_public', True) else 'private'

        return 'public'

    def get(self, request, pk=None):
        try:
            target_user = User.objects.get(id=pk) if pk else request.user
        except User.DoesNotExist:
            return Response({"error": "User not found"}, status=404)

        is_owner = request.user == target_user
        user_data = UserSerializer(target_user).data

        if target_user.profile_picture:
            user_data['profile_picture'] = request.build_absolute_uri(target_user.profile_picture.url)

        friend_status = 'none'
        request_id = None

        if not is_owner:
            is_friend = FriendRequest.objects.filter(
                (Q(sender=request.user, receiver=target_user) | Q(sender=target_user, receiver=request.user)),
                status='accepted'
            ).exists()

            if is_friend:
                friend_status = 'friends'
            else:
                sent_req = FriendRequest.objects.filter(
                    sender=request.user,
                    receiver=target_user,
                    status='pending'
                ).first()

                if sent_req:
                    friend_status = 'sent'
                else:
                    recv_req = FriendRequest.objects.filter(
                        sender=target_user,
                        receiver=request.user,
                        status='pending'
                    ).first()

                    if recv_req:
                        friend_status = 'received'
                        request_id = recv_req.id

        friend_requests = FriendRequest.objects.filter(
            (Q(sender=target_user) | Q(receiver=target_user)) & Q(status='accepted')
        )

        friends = []
        for req in friend_requests:
            friend = req.receiver if req.sender == target_user else req.sender
            pic_url = request.build_absolute_uri(friend.profile_picture.url) if friend.profile_picture else None

            friends.append({
                "id": str(friend.id),
                "username": friend.username,
                "profile_pic": pic_url
            })

        awards = []

        awards_qs = UserAward.objects.filter(user=target_user)
        for a in awards_qs:
            awards.append({
                "id": str(a.id),
                "award_type": None,
                "title": a.title,
                "award_name": a.title,
                "description": a.description,
                "given_by": a.given_by.username if a.given_by else "System",
                "chatroom_name": None
            })

        try:
            from chat.models import Award as ChatAward
        except ImportError:
            ChatAward = None

        if ChatAward:
            chat_awards_qs = ChatAward.objects.filter(
                student=target_user
            ).select_related('given_by', 'chatroom').order_by('-created_at')

            for a in chat_awards_qs:
                award_type_display = dict(ChatAward.AWARD_TYPES).get(a.award_type, a.award_type)
                awards.append({
                    "id": str(a.id),
                    "award_type": a.award_type,
                    "title": award_type_display,
                    "award_name": award_type_display,
                    "given_by": a.given_by.username if a.given_by else "Unknown",
                    "chatroom_name": a.chatroom.name if a.chatroom.name else "Group Chat"
                })

        raw_quizzes_qs = Quiz.objects.filter(created_by=target_user).order_by('-created_at')[:20]

        quizzes = []
        for q in raw_quizzes_qs:
            quiz_visibility = self.get_quiz_visibility(q)

            if not is_owner and quiz_visibility != 'public':
                continue

            quizzes.append({
                "id": str(q.id),
                "title": q.title,
                "visibility": quiz_visibility
            })

            if len(quizzes) >= 10:
                break

        if is_owner:
            lessons_qs = Lesson.objects.filter(created_by=target_user).order_by('-created_at')[:10]
        else:
            lessons_qs = Lesson.objects.filter(
                created_by=target_user,
                visibility='public'
            ).order_by('-created_at')[:10]

        lessons = [
            {
                "id": str(l.id),
                "title": l.title,
                "file": request.build_absolute_uri(l.file.url) if l.file else None,
                "visibility": getattr(l, 'visibility', 'public')
            }
            for l in lessons_qs
        ]

        data = {
            "user": user_data,
            "is_owner": is_owner,
            "friend_status": friend_status,
            "request_id": request_id,
            "awards": awards,
            "friends": friends,
            "quizzes": quizzes,
            "lessons": lessons
        }
        return Response(data)

    def put(self, request):
        return self.patch(request)

    def patch(self, request):
        user = request.user
        serializer = UserSerializer(user, data=request.data, partial=True)

        if serializer.is_valid():
            serializer.save()
            response_data = serializer.data

            if user.profile_picture:
                response_data['profile_picture'] = request.build_absolute_uri(user.profile_picture.url)

            return Response(response_data)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class DashboardStatsView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def get(self, request):
        user = request.user

        chatrooms_data = []
        try:
            from chat.models import Chatroom
            chatrooms_qs = Chatroom.objects.filter(members=user).order_by('-created_at')[:5]
            for c in chatrooms_qs:
                # Get last message for this room
                last_msg = c.messages.order_by('-created_at').first()
                chatrooms_data.append({
                    "id": str(c.id),
                    "name": c.name,
                    "members": c.members.count(),
                    "last_message": last_msg.content[:50] if last_msg and last_msg.content else "No messages yet"
                })
        except ImportError:
            pass

        if user.role == 'teacher':
            my_quizzes = Quiz.objects.filter(created_by=user)
            total_students = 0
            avg_score = 0
            score_distribution = []
            class_weaknesses = []
            pass_fail_data = {"passed": 0, "failed": 0, "pass_rate": 0}

            if QuizAttempt:
                student_ids = QuizAttempt.objects.filter(quiz__in=my_quizzes).values_list('user_id', flat=True).distinct()
                total_students = len(student_ids)
                
                agg = QuizAttempt.objects.filter(quiz__in=my_quizzes).aggregate(avg=Avg('percentage'))
                avg_score = round(agg['avg'], 1) if agg['avg'] else 0

                # 1. Score Distribution (Histogram)
                all_pcts = list(QuizAttempt.objects.filter(quiz__in=my_quizzes).values_list('percentage', flat=True))
                buckets = [0, 0, 0, 0, 0]
                for p in all_pcts:
                    if p <= 20: buckets[0] += 1
                    elif p <= 40: buckets[1] += 1
                    elif p <= 60: buckets[2] += 1
                    elif p <= 80: buckets[3] += 1
                    else: buckets[4] += 1
                
                score_distribution = [
                    {"range": "0-20%", "count": buckets[0], "color": "#f87171"},
                    {"range": "21-40%", "count": buckets[1], "color": "#fb923c"},
                    {"range": "41-60%", "count": buckets[2], "color": "#fbbf24"},
                    {"range": "61-80%", "count": buckets[3], "color": "#60a5fa"},
                    {"range": "81-100%", "count": buckets[4], "color": "#22c55e"},
                ]

                # 2. Class Weaknesses (Subjects)
                topic_stats = list(
                    QuizAttempt.objects.filter(quiz__in=my_quizzes)
                    .values('quiz__subject__name')
                    .annotate(avg_score=Avg('percentage'), count=Count('id'))
                    .order_by('avg_score')[:4]
                )
                class_weaknesses = [
                    {"name": t.get('quiz__subject__name') or "Unknown", "accuracy": round(t['avg_score']), "students": t['count']}
                    for t in topic_stats if t.get('quiz__subject__name')
                ]

                # 3. Pass / Fail Rates
                total_attempts = len(all_pcts)
                passed = sum(1 for p in all_pcts if p >= 60)
                pass_fail_data = {
                    "passed": passed,
                    "failed": total_attempts - passed,
                    "pass_rate": round((passed / total_attempts) * 100) if total_attempts > 0 else 0
                }

            data = {
                "role": "teacher", 
                "total_students": total_students, 
                "average_score": avg_score,
                "chatrooms": chatrooms_data, 
                "activity_data": [], 
                "performance_data": [], 
                "top_students": [],
                # NEW TEACHER ANALYTICS:
                "score_distribution": score_distribution,
                "class_weaknesses": class_weaknesses,
                "pass_fail_data": pass_fail_data
            }
        else:
            if not QuizAttempt:
                return Response({"role": "student", "quizzes_taken": 0, "average_score": 0, "study_streak": 0, "progress_data": [], "subject_data": [], "recent_quizzes": [], "recent_lessons": [], "chatrooms": chatrooms_data})

            attempts_data = list(
                QuizAttempt.objects.filter(user=user)
                .select_related('quiz', 'quiz__subject')
                .values('score', 'percentage', 'created_at', 'created_at__date', 'quiz__title', 'quiz__subject__name', 'quiz__subject')
            )
            total_attempts = len(attempts_data)

            if not attempts_data:
                return Response({"role": "student", "quizzes_taken": 0, "average_score": 0, "study_streak": 0, "progress_data": [], "subject_data": [], "recent_quizzes": [], "recent_lessons": [], "chatrooms": chatrooms_data})

            recent_quizzes = []
            for a in reversed(attempts_data):
                if len(recent_quizzes) < 5:
                    recent_quizzes.append({
                        "title": a.get('quiz__title', 'Quiz'),
                        "score": round(a['percentage'], 1) if a['percentage'] else 0,
                        "date": a['created_at'].strftime("%Y-%m-%d")
                    })

            avg_agg = QuizAttempt.objects.filter(user=user).aggregate(avg=Avg('percentage'))
            average_score = round(avg_agg['avg'], 1) if avg_agg['avg'] else 0

            attempt_dates = set(a['created_at__date'] for a in attempts_data)
            today = timezone.now().date()
            study_streak = 0
            check_date = today
            if check_date not in attempt_dates:
                check_date = today - timedelta(days=1)
            while check_date in attempt_dates:
                study_streak += 1
                check_date -= timedelta(days=1)

            sent_friends = FriendRequest.objects.filter(sender=user, status='accepted').values_list('receiver_id', flat=True)
            received_friends = FriendRequest.objects.filter(receiver=user, status='accepted').values_list('sender_id', flat=True)
            friend_ids = list(sent_friends) + list(received_friends)

            lessons_qs = Lesson.objects.filter(
                Q(visibility='public') | Q(created_by=user) | (Q(visibility='friends') & Q(created_by__in=friend_ids))
            ).order_by('-created_at')[:5]
            recent_lessons = [{"title": l.title, "subject": l.subject, "uploaded_by": l.created_by.username} for l in lessons_qs]

            six_months_ago = timezone.now() - timedelta(days=180)
            progress_qs = QuizAttempt.objects.filter(user=user, created_at__gte=six_months_ago).annotate(month=TruncMonth('created_at')).values('month').annotate(avg_score=Avg('percentage')).order_by('month')
            progress_data = [{"name": p['month'].strftime("%b"), "score": round(p['avg_score'], 1)} for p in progress_qs]

            subject_qs = QuizAttempt.objects.filter(user=user).values('quiz__subject__name', 'quiz__subject').annotate(avg=Avg('percentage')).order_by('-avg')[:4]
            colors = ['#4299e1', '#48bb78', '#ed8936', '#9f7aea']
            subject_data = []
            for i, s in enumerate(subject_qs):
                name = s.get('quiz__subject__name') or str(s.get('quiz__subject', 'Unknown'))
                if name and name != 'None':
                    subject_data.append({"name": name, "value": round(s['avg'], 1), "color": colors[i]})

            data = {
                "role": "student", "quizzes_taken": total_attempts, "average_score": average_score,
                "study_streak": study_streak, "progress_data": progress_data, "subject_data": subject_data,
                "recent_quizzes": recent_quizzes, "recent_lessons": recent_lessons, "chatrooms": chatrooms_data
            }
        return Response(data)


class DashboardAnalyticsView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def get(self, request):
        user = request.user
        empty_res = {
            "xp_earned": 0, "average_score": 0, "study_streak": 0, "streak_data": [],
            "accuracy_data": [{"name": "Correct", "value": 0, "color": "#22c55e"}, {"name": "Incorrect", "value": 0, "color": "#f87171"}],
            "score_distribution": [{"range": "0-20", "count": 0}, {"range": "21-40", "count": 0}, {"range": "41-60", "count": 0}, {"range": "61-80", "count": 0}, {"range": "81-100", "count": 0}],
            "weekly_comparison": [{"day": d, "thisWeek": 0, "lastWeek": 0} for d in ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]],
            "weak_topics": [], "strong_topics": [], "completion_data": {"completed": 0, "in_progress": 0, "abandoned": 0}
        }

        if not QuizAttempt:
            return Response(empty_res)

        attempts_data = list(
            QuizAttempt.objects.filter(user=user)
            .select_related('quiz', 'quiz__subject')
            .values('score', 'percentage', 'created_at', 'created_at__date', 'quiz__subject__name', 'quiz__subject')
        )

        if not attempts_data:
            return Response(empty_res)

        total_pct = 0
        total_correct = 0
        total_incorrect = 0
        percentages = []
        dates_set = set()

        for a in attempts_data:
            pct = a['percentage'] if a['percentage'] is not None else 0
            total_pct += pct
            percentages.append(pct)
            dates_set.add(a['created_at__date'])

            total_correct += a['score'] if a['score'] is not None else 0
            
            if pct > 0 and a['score'] is not None:
                total_q_calc = (a['score'] / pct) * 100
                total_incorrect += int(round(total_q_calc - a['score']))

        count = len(attempts_data)
        xp_earned = round(total_pct)
        average_score = round(total_pct / count, 1)

        today = timezone.now().date()
        study_streak = 0
        check_date = today
        if check_date not in dates_set:
            check_date = today - timedelta(days=1)
        while check_date in dates_set:
            study_streak += 1
            check_date -= timedelta(days=1)

        ninety_days_ago = today - timedelta(days=89)
        date_counts = {}
        for a in attempts_data:
            d = a['created_at__date']
            if d >= ninety_days_ago:
                date_counts[d] = date_counts.get(d, 0) + 1

        streak_data = []
        for i in range(90):
            d = ninety_days_ago + timedelta(days=i)
            streak_data.append({"date": d.strftime("%Y-%m-%d"), "count": date_counts.get(d, 0)})

        accuracy_data = [
            {"name": "Correct", "value": total_correct, "color": "#22c55e"},
            {"name": "Incorrect", "value": total_incorrect, "color": "#f87171"},
        ]

        buckets = [0, 0, 0, 0, 0]
        for p in percentages:
            if p <= 20: buckets[0] += 1
            elif p <= 40: buckets[1] += 1
            elif p <= 60: buckets[2] += 1
            elif p <= 80: buckets[3] += 1
            else: buckets[4] += 1

        score_distribution = [
            {"range": "0-20", "count": buckets[0]}, {"range": "21-40", "count": buckets[1]},
            {"range": "41-60", "count": buckets[2]}, {"range": "61-80", "count": buckets[3]},
            {"range": "81-100", "count": buckets[4]},
        ]

        today_dt = timezone.now()
        start_of_this_week = today_dt - timedelta(days=today_dt.weekday())
        start_of_this_week = start_of_this_week.replace(hour=0, minute=0, second=0, microsecond=0)
        start_of_last_week = start_of_this_week - timedelta(days=7)

        days_of_week = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
        weekly_comparison = []
        for i in range(7):
            last_s = start_of_last_week + timedelta(days=i)
            last_e = last_s + timedelta(days=1)
            this_s = start_of_this_week + timedelta(days=i)
            this_e = this_s + timedelta(days=1)
            weekly_comparison.append({
                "day": days_of_week[i],
                "thisWeek": sum(1 for a in attempts_data if this_s <= a['created_at'] < this_e),
                "lastWeek": sum(1 for a in attempts_data if last_s <= a['created_at'] < last_e)
            })

        topic_map = {}
        for a in attempts_data:
            name = a.get('quiz__subject__name') or str(a.get('quiz__subject', ''))
            if name and name != 'None':
                if name not in topic_map:
                    topic_map[name] = {'total_pct': 0, 'count': 0}
                topic_map[name]['total_pct'] += (a['percentage'] if a['percentage'] else 0)
                topic_map[name]['count'] += 1

        topic_list = [{'name': k, 'avg': round(v['total_pct'] / v['count']), 'count': v['count']} for k, v in topic_map.items()]
        topic_list.sort(key=lambda x: x['avg'])

        weak_topics = [{"name": t['name'], "accuracy": t['avg']} for t in topic_list[:2] if t['count'] >= 1]
        strong_topics = [{"name": t['name'], "accuracy": t['avg']} for t in list(reversed(topic_list))[:2] if t['count'] >= 1]

        completed = count

        return Response({
            "xp_earned": xp_earned, "average_score": average_score, "study_streak": study_streak,
            "streak_data": streak_data, "accuracy_data": accuracy_data, "score_distribution": score_distribution,
            "weekly_comparison": weekly_comparison, "weak_topics": weak_topics, "strong_topics": strong_topics,
            "completion_data": {"completed": completed, "in_progress": 0, "abandoned": 0}
        })


class SearchUsersView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def get(self, request):
        query = request.query_params.get('q', '')
        if len(query) < 2:
            return Response([])

        users = User.objects.filter(
            Q(username__icontains=query) |
            Q(unique_id__icontains=query) |
            Q(first_name__icontains=query) |
            Q(last_name__icontains=query)
        ).exclude(id=request.user.id)[:10]

        data = []
        for u in users:
            pic_url = None
            if u.profile_picture:
                pic_url = request.build_absolute_uri(u.profile_picture.url)

            is_friend = FriendRequest.objects.filter(
                (Q(sender=request.user) & Q(receiver=u) & Q(status='accepted')) |
                (Q(sender=u) & Q(receiver=request.user) & Q(status='accepted'))
            ).exists()

            request_sent = FriendRequest.objects.filter(
                sender=request.user, receiver=u, status='pending'
            ).exists()

            data.append({
                "id": str(u.id), "username": u.username,
                "unique_id": u.unique_id,
                "profile_pic": pic_url,
                "is_friend": is_friend, "request_sent": request_sent
            })
        return Response(data)


class SendFriendRequestView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def post(self, request, user_id):
        try:
            receiver = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response({"error": "User not found"}, status=404)

        if receiver == request.user:
            return Response({"error": "Cannot add self"}, status=400)

        req, created = FriendRequest.objects.get_or_create(
            sender=request.user, receiver=receiver
        )

        if not created:
            if req.status == 'accepted':
                return Response({"message": "Already friends"}, status=200)
            if req.status == 'pending':
                return Response({"message": "Request already sent"}, status=200)
            req.status = 'pending'
            req.save()
            return Response({"message": "Friend request sent!"})

        return Response({"message": "Friend request sent!"}, status=201)


class HandleFriendRequestView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def post(self, request, req_id):
        action = request.data.get('action')

        try:
            req = FriendRequest.objects.get(id=req_id, receiver=request.user)
        except FriendRequest.DoesNotExist:
            return Response({"error": "Request not found"}, status=404)

        if action == 'accept':
            req.status = 'accepted'
            req.save()
            return Response({"message": "Friend request accepted"})
        elif action == 'reject':
            req.status = 'rejected'
            req.save()
            return Response({"message": "Friend request rejected"})

        return Response({"error": "Invalid action"}, status=400)


class FriendListView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def get(self, request):
        requests = FriendRequest.objects.filter(
            (Q(sender=request.user) | Q(receiver=request.user)) & Q(status='accepted')
        )

        friends = []
        for req in requests:
            friend = req.receiver if req.sender == request.user else req.sender

            pic_url = None
            if friend.profile_picture:
                pic_url = request.build_absolute_uri(friend.profile_picture.url)

            friends.append({
                "id": str(friend.id), "username": friend.username,
                "profile_pic": pic_url,
                "is_online": friend.is_online
            })
        return Response(friends)


class PendingRequestsView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def get(self, request):
        reqs = FriendRequest.objects.filter(receiver=request.user, status='pending')
        data = []
        for r in reqs:
            data.append({
                "id": r.id,
                "from_user": {
                    "id": str(r.sender.id),
                    "username": r.sender.username
                }
            })
        return Response(data)


class NotificationsView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def get(self, request):
        notifications = []

        pending_requests = FriendRequest.objects.filter(
            receiver=request.user,
            status='pending'
        ).order_by('-created_at')

        for req in pending_requests:
            notifications.append({
                "id": req.id,
                "type": "friend_request",
                "message": f"{req.sender.username} sent you a friend request.",
                "sender_name": req.sender.username,
                "sender_pic": request.build_absolute_uri(req.sender.profile_picture.url) if req.sender.profile_picture else None,
                "status": "pending",
                "created_at": req.created_at
            })

        time_threshold = timezone.now() - timedelta(days=7)
        accepted_requests = FriendRequest.objects.filter(
            sender=request.user,
            status='accepted',
            created_at__gte=time_threshold
        ).order_by('-created_at')

        for req in accepted_requests:
            notifications.append({
                "id": req.id,
                "type": "friend_accepted",
                "message": f"{req.receiver.username} accepted your friend request!",
                "friend_name": req.receiver.username,
                "friend_pic": request.build_absolute_uri(req.receiver.profile_picture.url) if req.receiver.profile_picture else None,
                "status": "accepted",
                "created_at": req.created_at
            })

        return Response(notifications)


class ChatNotificationsView(APIView):
    """
    Returns unread chat messages from all rooms the user is a member of.
    Uses the read_at field on Message for proper unread tracking (Facebook-style).
    """
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def get(self, request):
        notifications = []

        try:
            from chat.models import Chatroom, Message
        except ImportError:
            return Response([])

        try:
            # Get all rooms where this user is a member
            rooms = Chatroom.objects.filter(members=request.user)

            for room in rooms:
                # Get the LAST unread message from others in this room
                # Unread = message from someone else, and read_at is NULL for this user
                last_unread_msg = (
                    Message.objects
                    .filter(
                        chatroom=room,
                        sender__isnull=False,
                    )
                    .exclude(sender=request.user)
                    .filter(read_at__isnull=True)
                    .order_by('-created_at')
                    .first()
                )

                if not last_unread_msg:
                    continue

                # Get sender info
                sender = last_unread_msg.sender
                sender_name = sender.username if sender else "Someone"
                sender_pic = None

                if sender and hasattr(sender, 'profile_picture') and sender.profile_picture:
                    try:
                        sender_pic = request.build_absolute_uri(sender.profile_picture.url)
                    except Exception:
                        pass

                # Get content preview
                content_preview = "Sent a message"
                if last_unread_msg.content:
                    content_preview = last_unread_msg.content[:120]
                elif last_unread_msg.message_type == 'file':
                    content_preview = "📎 Sent a file"
                elif last_unread_msg.message_type == 'image':
                    content_preview = "🖼️ Sent an image"
                elif last_unread_msg.message_type == 'quiz':
                    content_preview = "📝 Shared a quiz"
                elif last_unread_msg.message_type == 'lesson':
                    content_preview = "📚 Shared a lesson"

                # Get room name
                room_name = room.name if room.name else "Group Chat"

                # For direct messages, show the other person's name as room_name
                if room.is_direct:
                    try:
                        other_member = room.members.exclude(id=request.user.id).first()
                        if other_member:
                            room_name = other_member.username
                    except Exception:
                        pass

                # Count total unread in this room
                unread_count = (
                    Message.objects
                    .filter(chatroom=room)
                    .exclude(sender=request.user)
                    .filter(read_at__isnull=True)
                    .count()
                )

                notifications.append({
                    "id": f"chat_{room.id}_{last_unread_msg.id}",
                    "type": "chat_message",
                    "message": content_preview,
                    "sender_name": sender_name,
                    "sender_pic": sender_pic,
                    "room_name": room_name,
                    "room_id": str(room.id),
                    "unread_count": unread_count,
                    "status": "unread",
                    "created_at": last_unread_msg.created_at,
                })

            # Sort by most recent first, limit to 20
            notifications.sort(key=lambda x: x['created_at'], reverse=True)

        except Exception as e:
            print(f"ChatNotificationsView error: {e}")
            import traceback
            traceback.print_exc()
            return Response([])

        return Response(notifications[:20])


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def post(self, request):
        user = request.user
        old_password = request.data.get('old_password')
        new_password = request.data.get('new_password')

        if not old_password or not new_password:
            return Response({"error": "Both old and new passwords are required"}, status=status.HTTP_400_BAD_REQUEST)

        if not user.check_password(old_password):
            return Response({"error": "Incorrect old password"}, status=status.HTTP_400_BAD_REQUEST)

        if len(new_password) < 6:
             return Response({"error": "Password must be at least 6 characters"}, status=status.HTTP_400_BAD_REQUEST)

        user.set_password(new_password)
        user.save()
        update_session_auth_hash(request, user)

        return Response({"message": "Password changed successfully"})


class SubjectListView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def get(self, request):
        subjects = Subject.objects.filter(is_active=True).order_by('name')
        serializer = SubjectSerializer(subjects, many=True)
        return Response(serializer.data)

    def post(self, request):
        serializer = SubjectCreateSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            subject = serializer.save()
            response_serializer = SubjectSerializer(subject)
            return Response(response_serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class SubjectDetailView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def get_object(self, pk):
        try:
            return Subject.objects.get(pk=pk, is_active=True)
        except Subject.DoesNotExist:
            return None

    def get(self, request, pk):
        subject = self.get_object(pk)
        if not subject:
            return Response({"error": "Subject not found"}, status=status.HTTP_404_NOT_FOUND)
        serializer = SubjectSerializer(subject)
        return Response(serializer.data)

    def put(self, request, pk):
        subject = self.get_object(pk)
        if not subject:
            return Response({"error": "Subject not found"}, status=status.HTTP_404_NOT_FOUND)

        if subject.created_by != request.user:
            return Response({"error": "You can only update subjects you created"}, status=status.HTTP_403_FORBIDDEN)

        serializer = SubjectUpdateSerializer(subject, data=request.data)
        if serializer.is_valid():
            updated_subject = serializer.save()
            response_serializer = SubjectSerializer(updated_subject)
            return Response(response_serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, pk):
        subject = self.get_object(pk)
        if not subject:
            return Response({"error": "Subject not found"}, status=status.HTTP_404_NOT_FOUND)

        if subject.created_by != request.user:
            return Response({"error": "You can only delete subjects you created"}, status=status.HTTP_403_FORBIDDEN)

        subject.is_active = False
        subject.save()
        return Response({"message": "Subject deleted successfully"})