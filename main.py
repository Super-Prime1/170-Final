from flask import Flask, render_template, request, redirect, session
from sqlalchemy import create_engine, text

app = Flask(__name__)
app.secret_key = "123"   # Needed for session

conn_str = "mysql+pymysql://root:cset155@localhost/bankdb"
engine = create_engine(conn_str, echo=True)
conn = engine.connect()

@app.route('/')
def index():
    return render_template("index.html")


@app.route('/myaccount')
def myaccount():
    if 'user_id' not in session:
        return redirect('/login')

    # Load user info
    user_query = text("SELECT * FROM accounts WHERE accountid = :id")
    user = conn.execute(user_query, {"id": session['user_id']}).mappings().fetchone()

    # Load bank account info
    bank_query = text("SELECT * FROM bank_accounts WHERE user_id = :id")
    bank = conn.execute(bank_query, {"id": session['user_id']}).mappings().fetchone()

    # Load transaction history
    transactions = conn.execute(text("""SELECT date, type, amount, description FROM transactions
        WHERE user_id = :id
        ORDER BY date DESC
    """), {"id": session['user_id']}).fetchall()

    return render_template("myaccount.html", user=user, bank=bank, transactions=transactions)


@app.route('/approve/<int:pending_id>')
def approve(pending_id):
    # 1. Load pending user
    pending_query = text("SELECT * FROM pending_accounts WHERE id = :id")
    user = conn.execute(pending_query, {"id": pending_id}).mappings().fetchone()

    if not user:
        return "User not found"

    # 2. Insert into accounts
    insert_query = text("""
        INSERT INTO accounts 
        (username, first_name, last_name, ssn, address, phone, password, role)
        VALUES (:u, :f, :l, :s, :a, :p, :pw, 'user')
    """)

    conn.execute(insert_query, {
        "u": user['username'],
        "f": user['first_name'],
        "l": user['last_name'],
        "s": user['ssn'],
        "a": user['address'],
        "p": user['phone'],
        "pw": user['password']
    })
    conn.commit()

    # 3. Get new user ID
    new_user_id = conn.execute(
        text("SELECT accountid FROM accounts WHERE username = :u"),
        {"u": user['username']}
    ).scalar()

    # 4. Generate unique bank account number
    import random
    acct_num = "2026" + str(random.randint(100000, 999999))

    # 5. Insert into bank_accounts with starting balance = 0
    bank_insert = text("""
        INSERT INTO bank_accounts (user_id, account_number, balance)
        VALUES (:uid, :acct, 0.00)
    """)

    conn.execute(bank_insert, {"uid": new_user_id, "acct": acct_num})
    conn.commit()

    # 6. Delete from pending_accounts
    conn.execute(text("DELETE FROM pending_accounts WHERE id = :id"), {"id": pending_id})
    conn.commit()

    return redirect('/admin')

@app.route('/deny/<int:pending_id>')
def deny(pending_id):
    # Delete the pending account
    conn.execute(
        text("DELETE FROM pending_accounts WHERE id = :id"),
        {"id": pending_id}
    )
    conn.commit()

    return redirect('/admin')

#ADMIN
@app.route('/admin')
def admin():
    if 'role' not in session or session['role'] != 'admin':
        return redirect('/login')

    pending = conn.execute(text("SELECT * FROM pending_accounts")).mappings().fetchall()
    accounts = conn.execute(text("SELECT * FROM accounts")).mappings().fetchall()

    return render_template("admin.html", pending=pending, accounts=accounts)


# LOGIN
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        query = text("""
            SELECT * FROM accounts 
            WHERE username = :u AND password = :pw
        """)

        result = conn.execute(query, {"u": username, "pw": password}).mappings().fetchone()

        if result:
            session['user_id'] = result['accountid']
            session['role'] = result['role']

            if result['role'] == 'admin':
                return redirect('/admin')
            else:
                return redirect('/myaccount')

        return "Invalid credentials", 401

    return render_template("login.html")


# SIGNUP 
@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        username = request.form['username']
        first_name = request.form['first_name']
        last_name = request.form['last_name']
        ssn = request.form['ssn']
        address = request.form['address']
        phone = request.form['phone']
        password = request.form['password']

        query = text("""
            INSERT INTO pending_accounts 
            (username, first_name, last_name, ssn, address, phone, password)
            VALUES (:u, :f, :l, :s, :a, :p, :pw)
        """)

        conn.execute(query, {
            "u": username,
            "f": first_name,
            "l": last_name,
            "s": ssn,
            "a": address,
            "p": phone,
            "pw": password
        })
        conn.commit()


    # GET request → show signup page
    return render_template("signup.html")

# Money Mover
@app.route('/moneymover')
def moneymover():
    if 'user_id' not in session:
        return redirect('/login')

    user_query = text("SELECT * FROM accounts WHERE accountid = :id")
    user = conn.execute(user_query, {"id": session['user_id']}).mappings().fetchone()

    bank_query = text("SELECT * FROM bank_accounts WHERE user_id = :id")
    bank = conn.execute(bank_query, {"id": session['user_id']}).mappings().fetchone()

    return render_template("moneymover.html", user=user, bank=bank)

@app.route('/deposit', methods=['POST'])
def deposit():
    amount = float(request.form['amount'])
    card_number = request.form['card_number']
    exp_date = request.form['exp_date']
    ccv = request.form['ccv']
    user_id = session['user_id']

    # Update balance
    conn.execute(
        text("UPDATE bank_accounts SET balance = balance + :amt WHERE user_id = :uid"),
        {"amt": amount, "uid": user_id}
    )

    # Log transaction
    conn.execute(text("""
        INSERT INTO transactions (user_id, type, amount, description)
        VALUES (:uid, 'deposit', :amt, 'Deposit using card ending in ****')
    """), {"uid": user_id, "amt": amount})

    conn.commit()
    return redirect('/moneymover')


@app.route('/withdraw', methods=['POST'])
def withdraw():
    amount = float(request.form['amount'])
    user_id = session['user_id']

    # Check balance
    bal_query = text("SELECT balance FROM bank_accounts WHERE user_id = :uid")
    balance = conn.execute(bal_query, {"uid": user_id}).scalar()

    if balance < amount:
        return redirect('/moneymover')

    # Update balance
    conn.execute(
        text("UPDATE bank_accounts SET balance = balance - :amt WHERE user_id = :uid"),
        {"amt": amount, "uid": user_id}
    )

    # Insert transaction
    conn.execute(text("""
        INSERT INTO transactions (user_id, type, amount, description)
        VALUES (:uid, 'withdrawal', :amt, 'Withdrawal')
    """), {"uid": user_id, "amt": amount})

    conn.commit()
    return redirect('/moneymover')


@app.route('/transfer', methods=['POST'])
def transfer():
    recipient_acct = request.form['recipient']
    amount = float(request.form['amount'])
    sender_id = session['user_id']

    # Get sender balance
    bal_query = text("SELECT balance FROM bank_accounts WHERE user_id = :uid")
    sender_balance = conn.execute(bal_query, {"uid": sender_id}).scalar()

    if sender_balance < amount:
        return "Insufficient funds"

    # Get recipient user_id
    rec_query = text("SELECT user_id FROM bank_accounts WHERE account_number = :acct")
    recipient = conn.execute(rec_query, {"acct": recipient_acct}).scalar()

    if not recipient:
        return "Recipient not found"

    # Subtract from sender
    conn.execute(
        text("UPDATE bank_accounts SET balance = balance - :amt WHERE user_id = :uid"),
        {"amt": amount, "uid": sender_id}
    )

    # Add to recipient
    conn.execute(
        text("UPDATE bank_accounts SET balance = balance + :amt WHERE user_id = :uid"),
        {"amt": amount, "uid": recipient}
    )

    # Insert sender transaction
    conn.execute(text("""
        INSERT INTO transactions (user_id, type, amount, description)
        VALUES (:uid, 'transfer', :amt, CONCAT('Sent to account ', :acct))
    """), {"uid": sender_id, "amt": amount, "acct": recipient_acct})

    # Insert recipient transaction
    conn.execute(text("""
        INSERT INTO transactions (user_id, type, amount, description)
        VALUES (:uid, 'transfer', :amt, CONCAT('Received from account ', :acct))
    """), {"uid": recipient, "amt": amount, "acct": sender_id})

    conn.commit()
    return redirect('/moneymover')


@app.route('/SignOut')
def signout():
    session.clear()
    return redirect('/')

if __name__ == '__main__':
    app.run(debug=True)