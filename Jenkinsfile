pipeline {
    agent any
    options { timestamps(); timeout(time: 15, unit: 'MINUTES') }
    stages {
        stage('Setup') {
            steps {
                dir('backend') {
                    sh '''
                    python3 -m venv .venv
                    . .venv/bin/activate
                    pip install -r requirements.txt
                    '''
                }
            }
        }
        stage('Lint') {
            steps {
                dir('backend') {
                    sh '. .venv/bin/activate && flake8 .'
                }
            }
        }
        stage('Test') {
            environment { BITBUCKET_TOKEN = credentials('bitbucket-token') }
            steps {
                dir('backend') {
                    sh '. .venv/bin/activate && python -m pytest --junitxml=report.xml --cov=app'
                }
            }
        }
    }
    post {
        always { junit 'backend/report.xml' }
        failure { echo 'Build failed' }
        cleanup { cleanWs() }
    }
}
