from spaapp import app
from spaapp import index
from spaapp import admin

if __name__ == '__main__':
    with app.app_context():
        app.run(debug=True)