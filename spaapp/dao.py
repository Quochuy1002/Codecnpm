import hashlib
from datetime import datetime, timedelta
from sqlalchemy import func
import cloudinary.uploader

from spaapp import db, app, utils
from spaapp.models import (
    Branch, Category, Service, User, UserRoleEnum,
    Booking, BookingDetail, BookingStatusEnum,
    Receipt, ReceiptDetails, PaymentMethodEnum,
    TreatmentPlan, TreatmentDetail, Review, Notification
)


# ===== DANH MỤC, DỊCH VỤ, CHI NHÁNH =====
def load_branches():
    return Branch.query.order_by(Branch.id).all()


def load_categories():
    return Category.query.order_by(Category.id).all()


def load_services(kw=None, cate_id=None, page=1):
    query = Service.query.filter(Service.active.is_(True))

    if kw:
        query = query.filter(Service.name.contains(kw))

    if cate_id:
        query = query.filter(Service.category_id == int(cate_id))

    page_size = app.config['PAGE_SIZE']
    start = (page - 1) * page_size
    return query.order_by(Service.id).slice(start, start + page_size).all()


def count_services(kw=None, cate_id=None):
    query = Service.query.filter(Service.active.is_(True))
    if kw:
        query = query.filter(Service.name.contains(kw))
    if cate_id:
        query = query.filter(Service.category_id == int(cate_id))
    return query.count()


def load_all_active_services():
    return Service.query.filter(Service.active.is_(True)).order_by(Service.name).all()


def get_service_by_id(service_id):
    return Service.query.get(service_id)


# ===== USER & XÁC THỰC =====
def authenticate(username, password):
    password = str(hashlib.md5(password.strip().encode('utf-8')).hexdigest())
    return User.query.filter(
        User.username == username.strip(),
        User.password == password,
        User.active.is_(True)
    ).first()


def get_user_by_id(user_id):
    return User.query.get(int(user_id))


def check_existing_username(username):
    return User.query.filter(User.username == username.strip()).first()


def add_user(name, username, password, phone=None, email=None, avatar=None):
    password = str(hashlib.md5(password.strip().encode('utf-8')).hexdigest())
    u = User(
        name=name.strip(),
        username=username.strip(),
        password=password,
        phone=phone.strip() if phone else None,
        email=email.strip() if email else None,
        user_role=UserRoleEnum.CUSTOMER
    )
    if avatar and avatar.filename:
        res = cloudinary.uploader.upload(avatar)
        u.avatar = res['secure_url']

    db.session.add(u)
    db.session.commit()
    return u


# ===== THÔNG BÁO (MÔ PHỎNG ZALO / SMS) =====
def send_notification(user_id, content, channel='Zalo'):
    n = Notification(user_id=user_id, content=content, channel=channel)
    db.session.add(n)


def notify_branch_receptionists(branch_id, content):
    recs = User.query.filter_by(
        branch_id=branch_id, user_role=UserRoleEnum.RECEPTIONIST, active=True
    ).all()
    for r in recs:
        send_notification(r.id, content, channel='Hệ thống')


def get_user_notifications(user_id, limit=10):
    return Notification.query.filter_by(user_id=user_id).order_by(
        Notification.created_date.desc()
    ).limit(limit).all()


def count_unread_notifications(user_id):
    return Notification.query.filter_by(user_id=user_id, is_read=False).count()


def mark_notifications_read(user_id):
    Notification.query.filter_by(user_id=user_id, is_read=False).update({'is_read': True})
    db.session.commit()


# ===== KIỂM TRA KHUNG GIỜ & KTV RẢNH (UC01, UC02) =====
def count_pending_bookings(customer_id):
    return Booking.query.filter_by(
        customer_id=customer_id,
        status=BookingStatusEnum.PENDING
    ).count()


def count_active_technicians(branch_id):
    return User.query.filter_by(
        branch_id=branch_id,
        user_role=UserRoleEnum.TECHNICIAN,
        active=True
    ).count()


def count_busy_guests(branch_id, start_dt, end_dt, exclude_booking_id=None):
    query = Booking.query.filter(
        Booking.branch_id == branch_id,
        Booking.status.in_([
            BookingStatusEnum.PENDING,
            BookingStatusEnum.CONFIRMED,
            BookingStatusEnum.IN_PROGRESS
        ]),
        Booking.appointment_date < end_dt,
        Booking.end_date > start_dt
    )
    if exclude_booking_id:
        query = query.filter(Booking.id != exclude_booking_id)

    total = db.session.query(func.coalesce(func.sum(Booking.guest_count), 0)).filter(
        Booking.id.in_(query.with_entities(Booking.id))
    ).scalar()
    return int(total or 0)


def check_slot_available(branch_id, start_dt, end_dt, guest_count, exclude_booking_id=None):
    total_techs = count_active_technicians(branch_id)
    busy = count_busy_guests(branch_id, start_dt, end_dt, exclude_booking_id)
    available = max(0, total_techs - busy)
    return available >= guest_count, available


def get_available_slots(branch_id, date_str, guest_count=1, duration_minutes=60, exclude_booking_id=None):
    slots = []
    try:
        base_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return slots

    for time_str in utils.generate_time_slots():
        start_dt = datetime.strptime(f"{base_date} {time_str}", '%Y-%m-%d %H:%M')
        ok_time, _, end_dt = utils.validate_booking_time(start_dt, duration_minutes)
        if not ok_time:
            continue
        is_ok, available = check_slot_available(branch_id, start_dt, end_dt, guest_count, exclude_booking_id)
        slots.append({
            'time': time_str,
            'end_time': end_dt.strftime('%H:%M'),
            'available': available,
            'is_ok': is_ok
        })
    return slots


def get_nearest_suggestions(branch_id, start_dt, guest_count=1, duration_minutes=60, limit=3):
    suggestions = []
    for day_offset in range(0, 4):
        d_str = (start_dt.date() + timedelta(days=day_offset)).strftime('%Y-%m-%d')
        for s in get_available_slots(branch_id, d_str, guest_count, duration_minutes):
            if s['is_ok']:
                cand = datetime.strptime(f"{d_str} {s['time']}", '%Y-%m-%d %H:%M')
                if cand != start_dt:
                    suggestions.append({'date': d_str, 'time': s['time'], 'available': s['available']})
                    if len(suggestions) >= limit:
                        return suggestions
    return suggestions


def get_free_technicians(branch_id, start_dt, end_dt, exclude_booking_id=None):
    techs = User.query.filter_by(
        branch_id=branch_id, user_role=UserRoleEnum.TECHNICIAN, active=True
    ).all()

    busy_query = Booking.query.filter(
        Booking.branch_id == branch_id,
        Booking.technician_id.isnot(None),
        Booking.status.in_([BookingStatusEnum.CONFIRMED, BookingStatusEnum.IN_PROGRESS]),
        Booking.appointment_date < end_dt,
        Booking.end_date > start_dt
    )
    if exclude_booking_id:
        busy_query = busy_query.filter(Booking.id != exclude_booking_id)

    busy_ids = {b.technician_id for b in busy_query.all()}
    return [t for t in techs if t.id not in busy_ids]


# ===== ĐẶT LỊCH HẸN (UC01) =====
def create_booking(customer, branch_id, start_dt, end_dt, guest_count, note,
                   service_items, no_service_selected=False, phone=None):
    try:
        # Cập nhật SĐT nếu khách mới nhập
        if phone and phone.strip() != (customer.phone or ''):
            customer.phone = phone.strip()

        code = utils.generate_code('SPA')
        b = Booking(
            booking_code=code,
            appointment_date=start_dt,
            end_date=end_dt,
            guest_count=guest_count,
            note=note,
            no_service_selected=no_service_selected,
            status=BookingStatusEnum.PENDING,
            customer_id=customer.id,
            branch_id=branch_id
        )
        db.session.add(b)
        db.session.flush()

        names = []
        for item in service_items:
            svc = item['service']
            qty = int(item['quantity'])
            db.session.add(BookingDetail(
                booking_id=b.id,
                service_id=svc.id,
                quantity=qty,
                price=svc.price,        # Chốt giá BR5
                duration=svc.duration
            ))
            names.append(f"{svc.name} (x{qty})")

        svc_text = ', '.join(names) if names else 'Chưa chọn dịch vụ (tư vấn tại spa)'
        send_notification(
            customer.id,
            f"Đặt lịch thành công! Mã: {code} | {start_dt.strftime('%d/%m/%Y %H:%M')} | "
            f"{guest_count} người | {svc_text} | Trạng thái: Chờ xác nhận.",
            channel='Zalo'
        )
        notify_branch_receptionists(
            branch_id,
            f"Có lịch hẹn mới {code} từ {customer.name} lúc {start_dt.strftime('%d/%m %H:%M')}."
        )
        db.session.commit()
        return b
    except Exception:
        db.session.rollback()
        raise


def get_customer_bookings(customer_id):
    return Booking.query.filter_by(customer_id=customer_id).order_by(
        Booking.appointment_date.desc()
    ).all()


def get_booking_by_id(booking_id):
    return Booking.query.get(booking_id)


def cancel_booking(booking, reason, is_noshow=False):
    try:
        booking.status = BookingStatusEnum.CANCELLED
        booking.cancel_reason = reason
        if is_noshow:
            booking.customer.no_show_count = (booking.customer.no_show_count or 0) + 1
        send_notification(
            booking.customer_id,
            f"Lịch hẹn {booking.booking_code} đã bị hủy. Lý do: {reason or 'Theo yêu cầu'}",
            channel='Zalo'
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise


def reschedule_booking(booking, start_dt, end_dt, branch_id):
    try:
        booking.branch_id = branch_id
        booking.appointment_date = start_dt
        booking.end_date = end_dt
        booking.technician_id = None
        booking.status = BookingStatusEnum.PENDING
        send_notification(
            booking.customer_id,
            f"Yêu cầu đổi lịch {booking.booking_code} sang {start_dt.strftime('%d/%m/%Y %H:%M')} "
            f"đã được gửi, đang chờ lễ tân xác nhận lại.",
            channel='Zalo'
        )
        notify_branch_receptionists(
            branch_id,
            f"Khách hàng đổi lịch {booking.booking_code} sang {start_dt.strftime('%d/%m %H:%M')}, vui lòng xác nhận lại."
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise


# ===== LỄ TÂN & PHÂN CÔNG (UC02) =====
def get_receptionist_bookings(branch_id=None, status_filter=None):
    query = Booking.query
    if branch_id:
        query = query.filter_by(branch_id=branch_id)
    if status_filter and status_filter in BookingStatusEnum.__members__:
        query = query.filter_by(status=BookingStatusEnum[status_filter])
    return query.order_by(Booking.appointment_date.asc()).all()


def confirm_and_assign_booking(booking, receptionist, technician_id):
    try:
        booking.status = BookingStatusEnum.CONFIRMED
        booking.receptionist_id = receptionist.id
        booking.technician_id = technician_id
        tech = User.query.get(technician_id)
        send_notification(
            booking.customer_id,
            f"Lịch hẹn {booking.booking_code} lúc {booking.appointment_date.strftime('%d/%m/%Y %H:%M')} "
            f"đã ĐƯỢC XÁC NHẬN. KTV phụ trách: {tech.name}.",
            channel='Zalo'
        )
        send_notification(
            technician_id,
            f"Bạn được phân công lịch hẹn {booking.booking_code} ({booking.customer.name}) "
            f"lúc {booking.appointment_date.strftime('%d/%m/%Y %H:%M')}.",
            channel='Hệ thống'
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise


# ===== KỸ THUẬT VIÊN & LIỆU TRÌNH =====
def get_technician_bookings(tech_id):
    today = datetime.now().date()
    all_b = Booking.query.filter(
        Booking.technician_id == tech_id,
        Booking.status.in_([
            BookingStatusEnum.CONFIRMED,
            BookingStatusEnum.IN_PROGRESS,
            BookingStatusEnum.WAITING_PAYMENT
        ])
    ).order_by(Booking.appointment_date.asc()).all()

    today_list = [b for b in all_b if b.appointment_date.date() == today]
    upcoming_list = [b for b in all_b if b.appointment_date.date() != today]
    return today_list, upcoming_list


def start_booking(booking):
    try:
        booking.status = BookingStatusEnum.IN_PROGRESS
        if not booking.actual_start_time:
            booking.actual_start_time = datetime.now()
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise


def complete_service_detail(booking, detail, condition, result, products_used, note):
    try:
        detail.is_done = True
        plan = TreatmentPlan.query.filter_by(
            customer_id=booking.customer_id,
            service_id=detail.service_id
        ).first()
        if not plan:
            plan = TreatmentPlan(
                customer_id=booking.customer_id,
                technician_id=booking.technician_id,
                service_id=detail.service_id,
                total_sessions=1
            )
            db.session.add(plan)
            db.session.flush()

        db.session.add(TreatmentDetail(
            plan_id=plan.id,
            booking_id=booking.id,
            customer_condition=condition,
            result=result,
            products_used=products_used,
            note=note
        ))
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise


def finish_booking_to_payment(booking):
    try:
        booking.status = BookingStatusEnum.WAITING_PAYMENT
        notify_branch_receptionists(
            booking.branch_id,
            f"Lịch hẹn {booking.booking_code} đã thực hiện xong, đang CHỜ THANH TOÁN."
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise


def get_booking_treatment_logs(booking_id):
    return TreatmentDetail.query.filter_by(booking_id=booking_id).order_by(
        TreatmentDetail.performed_date.desc()
    ).all()


# ===== THANH TOÁN & HÓA ĐƠN (UC03) =====
def add_service_to_booking(booking, service, quantity=1):
    try:
        existing = BookingDetail.query.filter_by(booking_id=booking.id, service_id=service.id).first()
        if existing:
            existing.quantity += quantity
        else:
            db.session.add(BookingDetail(
                booking_id=booking.id,
                service_id=service.id,
                quantity=quantity,
                price=service.price,
                duration=service.duration
            ))
        booking.no_service_selected = False
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise


def create_receipt_from_booking(booking, staff, payment_method_enum):
    try:
        total = sum(d.price * d.quantity for d in booking.details)
        r = Receipt(
            invoice_code=utils.generate_code('HD'),
            total_amount=total,
            payment_method=payment_method_enum,
            is_paid=True,
            booking_id=booking.id,
            customer_id=booking.customer_id,
            staff_id=staff.id
        )
        db.session.add(r)
        db.session.flush()

        for d in booking.details:
            db.session.add(ReceiptDetails(
                receipt_id=r.id,
                service_id=d.service_id,
                quantity=d.quantity,
                price=d.price
            ))

        booking.status = BookingStatusEnum.COMPLETED
        send_notification(
            booking.customer_id,
            f"Cảm ơn quý khách đã thanh toán hóa đơn {r.invoice_code} "
            f"({total:,.0f} VNĐ - {payment_method_enum.value}). Hẹn gặp lại!",
            channel='Zalo'
        )
        db.session.commit()
        return r
    except Exception:
        db.session.rollback()
        raise


# ===== ĐÁNH GIÁ DỊCH VỤ =====
def get_service_reviews(service_id):
    return Review.query.filter_by(service_id=service_id).order_by(Review.created_date.desc()).all()


def add_review(customer_id, service_id, rating, comment):
    r = Review(customer_id=customer_id, service_id=service_id, rating=int(rating), comment=comment)
    db.session.add(r)
    db.session.commit()


# ===== THỐNG KÊ (ADMIN) =====
def count_services_by_cate():
    return (db.session.query(Category.id, Category.name, func.count(Service.id))
            .join(Service, Service.category_id == Category.id, isouter=True)
            .group_by(Category.id).all())


def count_bookings_by_status():
    rows = db.session.query(Booking.status, func.count(Booking.id)).group_by(Booking.status).all()
    return [(st.value, cnt) for st, cnt in rows]


def stats_revenue_by_service(kw=None):
    query = (db.session.query(Service.id, Service.name,
                              func.sum(ReceiptDetails.price * ReceiptDetails.quantity))
             .join(ReceiptDetails, ReceiptDetails.service_id == Service.id))
    if kw:
        query = query.filter(Service.name.contains(kw))
    return query.group_by(Service.id).all()


def stats_revenue_by_time(year=None, time='month'):
    year = int(year) if year and str(year).isdigit() else datetime.now().year
    if time not in ('month', 'quarter', 'year'):
        time = 'month'

    return (db.session.query(func.extract(time, Receipt.created_date),
                             func.sum(ReceiptDetails.price * ReceiptDetails.quantity))
            .join(ReceiptDetails, ReceiptDetails.receipt_id == Receipt.id)
            .filter(func.extract('year', Receipt.created_date) == year)
            .group_by(func.extract(time, Receipt.created_date))
            .order_by(func.extract(time, Receipt.created_date)).all())