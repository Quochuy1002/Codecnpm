import hashlib
from flask_admin.contrib.sqla import ModelView
from flask_admin import BaseView, expose, Admin, AdminIndexView
from wtforms.fields.numeric import FloatField
from flask_login import logout_user, current_user
from flask import redirect, request

from spaapp import app, db, dao
from spaapp.models import (
    Branch, Category, Service, User, Booking,
    Receipt, TreatmentPlan, Review, UserRoleEnum
)


class MyAdminIndexView(AdminIndexView):
    @expose('/')
    def index(self):
        return self.render(
            'admin/index.html',
            stats=dao.count_services_by_cate(),
            booking_stats=dao.count_bookings_by_status()
        )


admin = Admin(app=app, name="Spa Serenity Admin", index_view=MyAdminIndexView())


class AdminView(ModelView):
    def is_accessible(self) -> bool:
        return current_user.is_authenticated and current_user.user_role == UserRoleEnum.ADMIN


class BaseAdminView(BaseView):
    def is_accessible(self) -> bool:
        return current_user.is_authenticated and current_user.user_role == UserRoleEnum.ADMIN


class UserView(AdminView):
    column_list = ['id', 'name', 'username', 'phone', 'user_role', 'specialty', 'branch', 'active', 'no_show_count']
    column_searchable_list = ['name', 'username', 'phone']
    column_filters = ['user_role', 'active', 'branch_id']
    form_excluded_columns = ['customer_bookings', 'assigned_bookings', 'confirmed_bookings',
                             'customer_receipts', 'created_receipts', 'treatment_plans',
                             'managed_plans', 'reviews', 'notifications', 'managed_services']

    def on_model_change(self, form, model, is_created):
        # Tự động băm MD5 nếu Admin nhập mật khẩu mới (chưa phải chuỗi hex 32 ký tự)
        if model.password and (is_created or len(model.password) != 32):
            model.password = hashlib.md5(model.password.strip().encode('utf-8')).hexdigest()


class ServiceView(AdminView):
    column_list = ['id', 'name', 'price', 'duration', 'active', 'category']
    column_searchable_list = ['name']
    can_export = True
    edit_modal = True
    column_editable_list = ['name', 'active']
    column_filters = ['name', 'price', 'duration', 'category_id']
    form_overrides = {'price': FloatField}


class BookingView(AdminView):
    column_list = ['id', 'booking_code', 'customer', 'branch', 'technician', 'appointment_date', 'guest_count', 'status']
    column_searchable_list = ['booking_code']
    column_filters = ['status', 'appointment_date', 'branch_id']


class ReceiptView(AdminView):
    column_list = ['id', 'invoice_code', 'customer', 'staff', 'total_amount', 'payment_method', 'created_date']
    column_searchable_list = ['invoice_code']
    column_filters = ['payment_method', 'created_date']


class StatsView(BaseAdminView):
    @expose('/')
    def index(self):
        return self.render(
            'admin/stats.html',
            revenue_services=dao.stats_revenue_by_service(kw=request.args.get('kw')),
            revenue_time=dao.stats_revenue_by_time(
                time=request.args.get('time', 'month'),
                year=request.args.get('year')
            )
        )


class LogoutView(BaseAdminView):
    @expose('/')
    def index(self):
        logout_user()
        return redirect('/admin')


admin.add_view(AdminView(Branch, db.session, name='Chi nhánh'))
admin.add_view(AdminView(Category, db.session, name='Danh mục'))
admin.add_view(ServiceView(Service, db.session, name='Dịch vụ'))
admin.add_view(UserView(User, db.session, name='Nhân sự & KH'))
admin.add_view(BookingView(Booking, db.session, name='Lịch hẹn'))
admin.add_view(ReceiptView(Receipt, db.session, name='Hóa đơn'))
admin.add_view(AdminView(TreatmentPlan, db.session, name='Phiếu liệu trình'))
admin.add_view(AdminView(Review, db.session, name='Đánh giá'))
admin.add_view(StatsView(name='Thống kê'))
admin.add_view(LogoutView(name='Đăng xuất'))